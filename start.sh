#!/bin/bash
# iam-agentic-gateway : demarrage de la plateforme
# Usage : ./start.sh [--full] [--reset] [--logs]
#   --full    profil complet (ajoute Odoo, Keycloak, phpLDAPadmin)
#   --reset   recree les conteneurs (les volumes sont conserves)
#   --logs    suit les logs de la gateway apres le demarrage
set -eo pipefail
cd "$(dirname "$0")"

PROFILE_ARGS=()
RESET=false
SHOW_LOGS=false
for arg in "$@"; do
    case $arg in
        --full)  PROFILE_ARGS=(--profile full) ;;
        --reset) RESET=true ;;
        --logs)  SHOW_LOGS=true ;;
        *) echo "Option inconnue : $arg" >&2; exit 1 ;;
    esac
done

# .env : secrets de la gateway et mots de passe des systemes du labo (voir scripts/init_env.sh)
./scripts/init_env.sh

if [ "$RESET" = true ]; then
    docker compose "${PROFILE_ARGS[@]}" down --remove-orphans
fi

export LEAVER_PROFILE="${PROFILE_ARGS[1]:-light}"
echo "Demarrage du profil ${PROFILE_ARGS[1]:-light}..."
docker compose "${PROFILE_ARGS[@]}" up -d --build --wait --wait-timeout 600 || {
    echo "Certains services ne sont pas prets. Etat :" >&2
    docker compose "${PROFILE_ARGS[@]}" ps >&2
    exit 1
}

# Compte « administrator » de MidPoint : remplace le mot de passe d'usine (5ecr3t) par MIDPOINT_ADMIN_PASSWORD.
rotate_midpoint_admin() {
    local url=http://localhost:8080/midpoint new old=5ecr3t code
    new=$(sed -n 's/^MIDPOINT_ADMIN_PASSWORD=//p' .env | tail -1)
    [ -n "$new" ] || { echo "MIDPOINT_ADMIN_PASSWORD absent" >&2; return 1; }
    code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 20 -u "administrator:${new}" "$url/ws/rest/self" || true)
    [ "$code" = "200" ] && return 0
    code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 20 -u "administrator:${old}" "$url/ws/rest/self" || true)
    if [ "$code" != "200" ]; then
        echo "  !! MidPoint refuse MIDPOINT_ADMIN_PASSWORD et le mot de passe d'usine : verifier .env" >&2
        return 1
    fi
    code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 30 -u "administrator:${old}" -X PATCH \
        -H "Content-Type: application/json" \
        --data-binary @- "$url/ws/rest/users/00000000-0000-0000-0000-000000000002" <<JSON || true
{"objectModification": {"itemDelta": {"modificationType": "replace",
  "path": "credentials/password/value", "value": {"clearValue": "${new}"}}}}
JSON
)
    case $code in
        200|204|240|250) echo "  Mot de passe d'usine de MidPoint remplace par MIDPOINT_ADMIN_PASSWORD" ;;
        *) echo "  !! Changement du mot de passe MidPoint refuse (HTTP $code)" >&2; return 1 ;;
    esac
}
failed=0
rotate_midpoint_admin || failed=1

# Structure LDAP, ressource MidPoint, base Odoo, realm Keycloak (voir scripts/init_targets.sh)
if ! ./scripts/init_targets.sh; then
    echo "  !! Raccordement des cibles incomplet : relancer ./scripts/init_targets.sh" >&2
    failed=1
fi

check() {
    local name=$1 url=$2 code
    # Quelques essais : un service recree peut mettre quelques secondes a ouvrir son port.
    for _ in $(seq 1 15); do
        code=$(curl -sk -o /dev/null -w "%{http_code}" --max-time 5 "$url" || true)
        case $code in 200|301|302|303) break ;; esac
        sleep 2
    done
    case $code in
        200|301|302|303) echo "  OK  $name -> $url" ;;
        *) echo "  KO  $name -> $url (HTTP $code)" >&2; failed=1 ;;
    esac
}

echo ""
check "Console     " "http://localhost:3000"
check "Gateway API " "http://localhost:8000/health"
check "MidPoint    " "http://localhost:8080/midpoint"
if [ ${#PROFILE_ARGS[@]} -gt 0 ]; then
    check "Odoo        " "http://localhost:8069"
    check "Keycloak    " "http://localhost:8081"
    check "phpLDAPadmin" "http://localhost:8088"
fi

echo ""
echo "Premiere connexion : compte admin. Sans BOOTSTRAP_ADMIN_PASSWORD, le mot de passe initial est dans :"
echo "  docker compose logs gateway | grep initial_password"
if [ "$failed" -ne 0 ]; then
    echo "Démarrage incomplet : voir les lignes KO ou !! ci-dessus." >&2
    [ "$SHOW_LOGS" = true ] || exit 1
fi

if [ "$SHOW_LOGS" = true ]; then
    docker compose logs -f gateway
fi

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

if [ ! -f .env ]; then
    echo "Fichier .env absent : copie de .env.example." >&2
    cp .env.example .env
fi

# Remplit une variable vide du .env avec un secret aleatoire (sans toucher aux valeurs existantes).
fill_secret() {
    local name=$1 value=$2
    if grep -qE "^${name}=$" .env; then
        sed -i.bak "s|^${name}=$|${name}=${value}|" .env && rm -f .env.bak
        echo "  ${name} genere dans .env"
    elif ! grep -qE "^${name}=" .env; then
        echo "${name}=${value}" >> .env
        echo "  ${name} genere dans .env"
    fi
}
fill_secret JWT_SECRET_KEY "$(openssl rand -hex 32)"
fill_secret APP_ENCRYPTION_KEY "$(openssl rand -base64 32 | tr '+/' '-_')"
fill_secret WEBHOOK_TOKEN "$(openssl rand -hex 24)"

if [ "$RESET" = true ]; then
    docker compose "${PROFILE_ARGS[@]}" down --remove-orphans
fi

echo "Demarrage du profil ${PROFILE_ARGS[1]:-light}..."
docker compose "${PROFILE_ARGS[@]}" up -d --build --wait --wait-timeout 600 || {
    echo "Certains services ne sont pas prets. Etat :" >&2
    docker compose "${PROFILE_ARGS[@]}" ps >&2
    exit 1
}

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
        *) echo "  KO  $name -> $url (HTTP $code)" ;;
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

if [ "$SHOW_LOGS" = true ]; then
    docker compose logs -f gateway
fi

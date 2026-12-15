#!/bin/bash
# Diagnostic local du profil livré. Accumuler les échecs au lieu de sortir au premier.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
required=(midpoint-postgres midpoint gateway gateway-db gateway-frontend redis qdrant openldap intranet-db)
profile=()
case ${1:-} in
    --full) required+=(odoo-db odoo keycloak-db keycloak phpldapadmin); profile=(--profile full) ;;
    "") ;;
    *) echo "Usage : $0 [--full]" >&2; exit 2 ;;
esac
ok=0
failed=0
check() {
    local label=$1
    shift
    if "$@" >/dev/null 2>&1; then
        printf 'OK  %s\n' "$label"
        ((ok+=1))
    else
        printf 'KO  %s\n' "$label" >&2
        ((failed+=1))
    fi
}
check "Docker" docker info
check "Compose" docker compose version
check "Configuration" docker compose "${profile[@]}" config --quiet
services=$(docker compose "${profile[@]}" ps --status running --services 2>/dev/null) || services=""
for service in "${required[@]}"; do
    check "$service en cours d’exécution" grep -Fxq "$service" <<< "$services"
done
check "API" curl --fail --max-time 5 http://localhost:8000/health
check "Console" curl --fail --max-time 5 http://localhost:3000/
check "MidPoint" curl --fail --max-time 5 http://localhost:8080/midpoint/
printf 'Réussis %d  ·  Échecs %d\n' "$ok" "$failed"
exit "$((failed > 0))"

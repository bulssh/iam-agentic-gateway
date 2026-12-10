#!/bin/bash
# Remet les donnees de demonstration dans leur etat initial (voir docs/DEMO.md).
# Usage : ./scripts/demo_reset.sh [--oui] [--sans-cibles]
#   --oui          ne pas demander de confirmation
#   --sans-cibles  ne pas supprimer les comptes crees dans MidPoint, OpenLDAP, Odoo, Keycloak, intranet
set -eo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."

CONFIRM=1
OPTIONS=()
for arg in "$@"; do
    case "$arg" in
        --oui) CONFIRM=0 ;;
        --sans-cibles) OPTIONS+=("--sans-cibles") ;;
        *) echo "Option inconnue : $arg" >&2; exit 2 ;;
    esac
done

if ! docker compose ps --status running --services | grep -qx gateway; then
    echo "La gateway ne tourne pas : lance d'abord ./start.sh" >&2
    exit 1
fi

docker compose exec -T gateway mkdir -p /tmp/demo
for f in load_synthetic_data.py demo_setup.py demo_reset.py; do
    docker compose cp "scripts/$f" "gateway:/tmp/demo/$f"
done
docker compose cp datasets/synthetic gateway:/tmp/demo/synthetic

docker compose exec -T gateway python /tmp/demo/demo_reset.py /tmp/demo/synthetic --simulation "${OPTIONS[@]}"
if [ "$CONFIRM" = 1 ]; then
    read -r -p "Supprimer ces demandes et recharger le jeu de demonstration ? [o/N] " answer
    case "$answer" in o|O|oui|OUI) ;; *) echo "Rien n'a ete modifie."; exit 0 ;; esac
fi
docker compose exec -T gateway python /tmp/demo/demo_reset.py /tmp/demo/synthetic "${OPTIONS[@]}"

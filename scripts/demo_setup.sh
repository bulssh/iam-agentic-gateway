#!/bin/bash
# Prepare la demonstration une fois la plateforme demarree (./start.sh) :
# charge le jeu synthetique et cree les comptes de demonstration de la console.
# Usage : ./scripts/demo_setup.sh
set -eo pipefail
# Git Bash (Windows) : ne pas convertir les chemins du conteneur (/tmp/demo...)
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."

if ! docker compose ps --status running --services | grep -qx gateway; then
    echo "La gateway ne tourne pas : lance d'abord ./start.sh" >&2
    exit 1
fi

docker compose exec -T gateway mkdir -p /tmp/demo
docker compose cp scripts/load_synthetic_data.py gateway:/tmp/demo/load_synthetic_data.py
docker compose cp scripts/demo_setup.py gateway:/tmp/demo/demo_setup.py
docker compose cp datasets/synthetic gateway:/tmp/demo/synthetic
docker compose exec -T gateway python /tmp/demo/demo_setup.py /tmp/demo/synthetic

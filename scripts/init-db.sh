#!/bin/bash
# Gateway IAM - Database Initialization Script

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo "========================================"
echo "  Gateway IAM - Database Initialization"
echo "========================================"

cd "$PROJECT_DIR"

# Wait for database to be ready
echo "Waiting for database to be ready..."
sleep 5

# Le conteneur applique deja les migrations au demarrage ; ce script sert a les rejouer a la main
echo "Running database migrations..."
docker compose exec -T gateway alembic upgrade head

echo ""
echo "Database initialization completed!"
echo ""

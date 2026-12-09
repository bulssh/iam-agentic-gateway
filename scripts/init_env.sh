#!/bin/bash
# Prepare le fichier .env : cree .env depuis .env.example s'il manque, puis remplit les secrets vides.
# Appele par start.sh ; peut etre lance seul : ./scripts/init_env.sh
#
# Secrets de la gateway (JWT_SECRET_KEY, APP_ENCRYPTION_KEY, WEBHOOK_TOKEN) : toujours generes.
#
# Mots de passe des systemes du labo (MidPoint, OpenLDAP, Odoo, Keycloak, intranet, base de la gateway) :
#   - generes si le volume Docker qui les conserve n'existe pas encore (premiere installation) ;
#   - sinon, la valeur d'usine historique est ecrite dans .env, car ces mots de passe ne s'appliquent
#     qu'a l'initialisation du volume : en changer casserait une installation existante.
#     Pour passer aux mots de passe generes : docker compose --profile full down -v (efface les donnees),
#     vider les lignes concernees dans .env, puis ./start.sh.
# Une valeur deja presente dans .env n'est jamais modifiee.
set -eo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
    echo "Fichier .env absent : copie de .env.example." >&2
    cp .env.example .env
fi

if ! docker info >/dev/null 2>&1; then
    echo "Docker ne repond pas : impossible de savoir si des volumes existent deja." >&2
    echo "Lancer Docker puis recommencer (aucun mot de passe n'a ete ecrit)." >&2
    exit 1
fi

env_value() {
    sed -n "s/^$1=//p" .env | tail -1
}

PROJECT=$(env_value COMPOSE_PROJECT_NAME)
PROJECT=${COMPOSE_PROJECT_NAME:-${PROJECT:-$(basename "$PWD" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9_-')}}

# Ecrit NAME=VALUE si la variable est absente ou vide dans .env ; ne touche jamais une valeur existante.
set_if_empty() {
    local name=$1 value=$2 note=$3
    if grep -qE "^${name}=.+" .env; then
        return 0
    fi
    if grep -qE "^${name}=$" .env; then
        sed -i.bak "s|^${name}=$|${name}=${value}|" .env && rm -f .env.bak
    else
        echo "${name}=${value}" >> .env
    fi
    echo "  ${name} ${note}"
}

volume_exists() {
    [ -n "$(docker volume ls -q \
        --filter "label=com.docker.compose.project=${PROJECT}" \
        --filter "label=com.docker.compose.volume=$1")" ]
}

hex() { openssl rand -hex "$1"; }

# Mot de passe de la cible : genere pour une installation neuve, valeur historique si le volume existe.
target_secret() {
    local name=$1 volume=$2 legacy=$3 generated=$4
    if grep -qE "^${name}=.+" .env; then
        return 0
    fi
    if volume_exists "$volume"; then
        set_if_empty "$name" "$legacy" "= valeur historique (volume ${volume} deja initialise)"
    else
        set_if_empty "$name" "$generated" "genere dans .env"
    fi
}

# Secrets de la gateway
set_if_empty JWT_SECRET_KEY "$(hex 32)" "genere dans .env"
set_if_empty APP_ENCRYPTION_KEY "$(openssl rand -base64 32 | tr '+/' '-_')" "genere dans .env"
set_if_empty WEBHOOK_TOKEN "$(hex 24)" "genere dans .env"

# Mots de passe des systemes du labo (hexadecimal : sans caractere a echapper dans une URL ou un DN)
target_secret GATEWAY_DB_PASSWORD      gateway_db_data        gateway  "$(hex 16)"
target_secret MIDPOINT_DB_PASSWORD     midpoint_postgres_data midpoint "$(hex 16)"
target_secret LDAP_ADMIN_PASSWORD      openldap_data          secret   "$(hex 16)"
target_secret LDAP_CONFIG_PASSWORD     openldap_config        config   "$(hex 16)"
target_secret LDAP_READONLY_PASSWORD   openldap_data          readonly "$(hex 16)"
target_secret INTRANET_DB_PASSWORD     intranet_db_data       intranet "$(hex 16)"
target_secret ODOO_DB_PASSWORD         odoo_db_data           odoo     "$(hex 16)"
target_secret ODOO_ADMIN_PASSWORD      odoo_db_data           admin    "$(hex 16)"
target_secret KEYCLOAK_DB_PASSWORD     keycloak_db_data       keycloak "$(hex 16)"
target_secret KEYCLOAK_ADMIN_PASSWORD  keycloak_db_data       admin    "$(hex 16)"
# Compte « administrator » de MidPoint : livre avec 5ecr3t, start.sh le remplace par cette valeur
# une fois MidPoint pret (y compris sur une installation existante). Majuscule, minuscule, chiffre
# et tiret pour satisfaire la politique de mot de passe de MidPoint.
set_if_empty MIDPOINT_ADMIN_PASSWORD "Mp9-$(hex 6)-$(openssl rand -base64 12 | tr -dc 'A-Za-z0-9')" "genere dans .env"

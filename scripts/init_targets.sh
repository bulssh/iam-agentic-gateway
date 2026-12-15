#!/bin/bash
# Raccorde les systemes cibles du labo (appele par start.sh une fois les conteneurs prets ; idempotent).
#   1. OpenLDAP  : branches ou=users et ou=groups, groupes des roles metier (grp-*).
#   2. MidPoint  : ressource OpenLDAP (comptes et groupes), puis lecture des groupes existants.
#   3. Odoo      : base « odoo » creee au premier lancement, mot de passe du compte admin = ODOO_ADMIN_PASSWORD.
#   4. Keycloak  : realm « gateway ».
# Odoo et Keycloak ne sont traites que s'ils tournent (profil complet).
# Usage : ./scripts/init_targets.sh
set -eo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."

env_value() { sed -n "s/^$1=//p" .env | tail -1; }
running() { docker compose ps --status running --services 2>/dev/null | grep -qx "$1"; }

LDAP_PW=$(env_value LDAP_ADMIN_PASSWORD)
MP_PW=$(env_value MIDPOINT_ADMIN_PASSWORD)
MP_URL=http://localhost:8080/midpoint
LDAP_RESOURCE_OID=5e1f0001-0000-4000-8000-00000000da01

echo "Raccordement des systemes cibles :"

# 1. OpenLDAP ---------------------------------------------------------------
if running openldap; then
    # Au premier demarrage, l'image initialise l'annuaire avant d'ouvrir le port : on l'attend.
    for _ in $(seq 1 30); do
        docker compose exec -T openldap ldapwhoami -x -H ldap://localhost -D cn=admin,dc=example,dc=com \
            -w "$LDAP_PW" > /dev/null 2>&1 && break
        sleep 2
    done
    # -c : continue sur les entrees deja presentes (code 68)
    docker compose exec -T openldap ldapadd -c -x -H ldap://localhost -D cn=admin,dc=example,dc=com \
        -w "$LDAP_PW" < infrastructure/targets/ldap-structure.ldif > /dev/null 2>&1 || true
    groups=$(docker compose exec -T openldap ldapsearch -x -LLL -H ldap://localhost -D cn=admin,dc=example,dc=com \
        -w "$LDAP_PW" -b ou=groups,dc=example,dc=com "(objectClass=groupOfNames)" cn 2>/dev/null || true)
    if echo "$groups" | grep -q "^cn: grp-"; then
        echo "  OK  OpenLDAP : ou=users, ou=groups et groupes grp-*"
    else
        echo "  KO  OpenLDAP : structure absente (mot de passe LDAP_ADMIN_PASSWORD ?)" >&2
    fi
fi

# 2. MidPoint ---------------------------------------------------------------
if running midpoint; then
    payload=$(mktemp)
    sed "s|__LDAP_ADMIN_PASSWORD__|${LDAP_PW}|" infrastructure/targets/midpoint-resource-openldap.xml > "$payload"
    code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 60 -u "administrator:${MP_PW}" -X PUT \
        -H "Content-Type: application/xml" --data-binary @"$payload" \
        "$MP_URL/ws/rest/resources/$LDAP_RESOURCE_OID" || true)
    rm -f "$payload"
    # Juste apres le demarrage, MidPoint peut tester la ressource avant qu'OpenLDAP accepte les connexions :
    # quelques nouvelles tentatives evitent un faux echec.
    for attempt in 1 2 3 4 5 6; do
        test_result=$(curl -s --max-time 60 -u "administrator:${MP_PW}" -X POST -H "Accept: application/json" \
            "$MP_URL/ws/rest/resources/$LDAP_RESOURCE_OID/test" || true)
        echo "$test_result" | grep -Eq '"status" *: *"success"' && break
        if [ "$attempt" -lt 6 ]; then sleep 10; fi
    done
    # Lecture des groupes : MidPoint en garde une trace, ce qui permet aux roles de les designer.
    curl -s -o /dev/null --max-time 60 -u "administrator:${MP_PW}" -X POST -H "Content-Type: application/xml" \
        "$MP_URL/ws/rest/shadows/search" --data-binary "<q:query xmlns:q=\"http://prism.evolveum.com/xml/ns/public/query-3\" xmlns:ri=\"http://midpoint.evolveum.com/xml/ns/public/resource/instance-3\"><q:filter><q:and><q:ref><q:path>resourceRef</q:path><q:value oid=\"$LDAP_RESOURCE_OID\"/></q:ref><q:equal><q:path>objectClass</q:path><q:value>ri:groupOfNames</q:value></q:equal></q:and></q:filter></q:query>" || true
    case $code in
        200|201|202|204)
            if echo "$test_result" | grep -q '"status" *: *"success"' || echo "$test_result" | grep -q '"status":"success"'; then
                echo "  OK  MidPoint : ressource OpenLDAP chargee et testee"
            else
                echo "  !!  MidPoint : ressource OpenLDAP chargee, test de connexion en echec" >&2
            fi ;;
        *) echo "  KO  MidPoint : chargement de la ressource OpenLDAP refuse (HTTP $code)" >&2 ;;
    esac
fi

# 3. Odoo ---------------------------------------------------------------------
if running odoo; then
    ODOO_DB_PW=$(env_value ODOO_DB_PASSWORD)
    ODOO_ADMIN_PW=$(env_value ODOO_ADMIN_PASSWORD)
    ODOO_ARGS=(--db_host odoo-db --db_user odoo --db_password "$ODOO_DB_PW" -d odoo --no-http)
    initialized=$(docker compose exec -T odoo-db psql -U odoo -d odoo -tAc \
        "SELECT 1 FROM information_schema.tables WHERE table_name = 'res_users'" 2>/dev/null | tr -d '[:space:]' || true)
    if [ "$initialized" != "1" ]; then
        echo "  ..  Odoo : creation de la base (une a deux minutes)"
        docker compose exec -T odoo odoo "${ODOO_ARGS[@]}" -i base --without-demo=all --stop-after-init > /dev/null 2>&1 || true
    fi
    # Mot de passe du compte admin : celui de .env (attendu par la gateway)
    printf "u = env.ref('base.user_admin')\nu.password = %s\nenv.cr.commit()\n" "'${ODOO_ADMIN_PW}'" \
        | docker compose exec -T odoo odoo shell "${ODOO_ARGS[@]}" > /dev/null 2>&1 || true
    auth=$(curl -s --max-time 20 -H "Content-Type: text/xml" http://localhost:8069/xmlrpc/2/common --data-binary \
        "<?xml version='1.0'?><methodCall><methodName>authenticate</methodName><params><param><value><string>odoo</string></value></param><param><value><string>admin</string></value></param><param><value><string>${ODOO_ADMIN_PW}</string></value></param><param><value><struct></struct></value></param></params></methodCall>" || true)
    if echo "$auth" | grep -q "<int>"; then
        echo "  OK  Odoo : base odoo prete, compte admin = ODOO_ADMIN_PASSWORD"
    else
        echo "  KO  Odoo : connexion du compte admin impossible" >&2
    fi
fi

# 4. Keycloak -----------------------------------------------------------------
if running keycloak; then
    KC_PW=$(env_value KEYCLOAK_ADMIN_PASSWORD)
    kcadm() { docker compose exec -T keycloak /opt/keycloak/bin/kcadm.sh "$@"; }
    ready=false
    for _ in $(seq 1 30); do
        if kcadm config credentials --server http://localhost:8080 --realm master --user admin \
            --password "$KC_PW" > /dev/null 2>&1; then ready=true; break; fi
        sleep 4
    done
    if [ "$ready" = true ]; then
        kcadm get realms/gateway > /dev/null 2>&1 \
            || kcadm create realms -s realm=gateway -s enabled=true -s displayName="Gateway IAM" > /dev/null 2>&1 || true
        if kcadm get realms/gateway > /dev/null 2>&1; then
            echo "  OK  Keycloak : realm gateway"
        else
            echo "  KO  Keycloak : creation du realm gateway impossible" >&2
        fi
    else
        echo "  KO  Keycloak : connexion du compte admin impossible (KEYCLOAK_ADMIN_PASSWORD ?)" >&2
    fi
fi

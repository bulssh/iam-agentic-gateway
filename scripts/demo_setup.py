"""Prepare la demonstration : jeu synthetique + comptes de la console.

Execute DANS le conteneur gateway par scripts/demo_setup.sh (il y trouve
DATABASE_URL et les dependances). Idempotent : relancer ne cree pas de doublon.

Etapes : jeu synthetique, comptes de la console, connecteurs du labo (affichage et test
sur le tableau de bord), reconciliation sur l'instantane des cibles (17 ecarts plantes),
puis une surveillance de nuit (constats prets pour la demo).

Comptes crees (un seul mot de passe, genere et affiche une fois) :
    julie.bernard  manager  responsable comptabilite (equipe FIN)
    mehdi.haddad   manager  responsable RH (equipe HR)
    rh1, rh2       hr       validation de niveau 2 (le demandeur ne valide jamais sa demande)
    auditeur       auditor  lecture seule
"""
import asyncio
import json
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, "/app")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from load_synthetic_data import run as load_dataset  # noqa: E402

DEMO_USERS = [
    ("julie.bernard", ["manager"], "Julie Bernard"),
    ("mehdi.haddad", ["manager"], "Mehdi Haddad"),
    ("rh1", ["hr"], "RH un"),
    ("rh2", ["hr"], "RH deux"),
    ("auditeur", ["auditor"], "Auditeur"),
]


async def main(data_dir: Path) -> None:
    from app.core.database import async_session
    from app.services.user_service import UserService

    counts = await load_dataset(data_dir, os.environ["DATABASE_URL"], reset=True)
    print("Jeu synthetique charge :")
    for table, n in counts.items():
        print(f"  {table:40} {n}")

    password = "Demo-" + secrets.token_urlsafe(9)
    created = []
    async with async_session() as session:
        users = UserService(session)
        for username, roles, full_name in DEMO_USERS:
            if await users.get_user_by_username(username):
                continue
            await users.create_user(username, f"{username}@example.com", password, roles,
                                    full_name=full_name, must_change_password=False)
            created.append(username)
        await session.commit()

    if created:
        print("\nComptes de demonstration crees : " + ", ".join(created))
        print(f"Mot de passe commun (note-le, il n'est affiche qu'une fois) : {password}")
    else:
        print("\nComptes de demonstration deja presents (mot de passe inchange).")


def demo_connectors() -> list[dict]:
    """Connecteurs du labo, avec les mots de passe de .env transmis au conteneur gateway."""
    from urllib.parse import urlsplit

    intranet = urlsplit(os.environ.get("INTRANET_DB_URL", ""))
    return [
        {"name": "openldap-labo", "connector_type": "ldap", "connector_subtype": "openldap",
         "display_name": "OpenLDAP (labo)", "description": "Annuaire du profil Docker",
         "configuration": {"host": "openldap", "port": 389, "bind_dn": "cn=admin,dc=example,dc=com",
                           "bind_password": os.environ.get("LDAP_BIND_PASSWORD", ""),
                           "base_dn": "dc=example,dc=com"}},
        {"name": "intranet-labo", "connector_type": "sql", "connector_subtype": "postgresql",
         "display_name": "Intranet (labo)", "description": "Base PostgreSQL de l'intranet",
         "configuration": {"host": "intranet-db", "port": 5432, "database": "intranet",
                           "username": intranet.username or "intranet", "password": intranet.password or "",
                           "ssl_mode": "disable"}},
    ]


async def seed_connectors() -> None:
    from sqlalchemy import text

    from app.core.database import async_session
    from app.models.connector import ConnectorCreate
    from app.services.connector_management_service import ConnectorManagementService

    async with async_session() as session:
        service = ConnectorManagementService(session)
        for conf in demo_connectors():
            exists = (await session.execute(text("SELECT 1 FROM connector_configurations WHERE name = :n"),
                                            {"n": conf["name"]})).first()
            if exists:
                continue
            await service.create_connector(ConnectorCreate(**conf, auto_create_in_midpoint=False),
                                           created_by="demo_setup")
            print(f"  connecteur {conf['name']} ajoute (mot de passe chiffre en base)")
        results = await service.run_health_checks()
        ok = sum(1 for r in results.values() if r.success)
        print(f"  test des connecteurs : {ok}/{len(results)} joignable(s)")


async def reconcile_and_monitor(data_dir: Path) -> None:
    from app.ai import monitoring
    from app.core.database import async_session
    from app.services.audit_service import ActorType
    from app.services.reconciliation_service import ReconciliationService, snapshot_source

    snapshot = json.loads((data_dir / "target_accounts.json").read_text(encoding="utf-8"))
    snapshot.pop("_planted", None)
    async with async_session() as session:
        job = await ReconciliationService(session).run(list(snapshot), snapshot_source(snapshot), "snapshot",
                                                       "demo_setup", actor_type=ActorType.SYSTEM)
    print(f"  reconciliation sur l'instantane : {json.dumps(job.get('stats') or {}, ensure_ascii=False)}")
    print("  surveillance de nuit en cours (jusqu'a une minute avec le modele)...")
    async with async_session() as session:
        result = await monitoring.run(session, triggered_by="demo_setup")
    by = ((result or {}).get("conclusion") or {}).get("by_severity") or {}
    print(f"  surveillance : {sum(by.values())} constat(s) {json.dumps(by)}")


async def extras(data_dir: Path) -> None:
    print("\nTableau de bord :")
    for step in (seed_connectors(), reconcile_and_monitor(data_dir)):
        try:
            await step
        except Exception as exc:  # la demo reste utilisable sans ces complements
            print(f"  etape ignoree : {exc}")


if __name__ == "__main__":
    data = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/demo/synthetic")

    async def everything():
        await main(data)
        await extras(data)

    asyncio.run(everything())  # une seule boucle : le pool de connexions y est lie

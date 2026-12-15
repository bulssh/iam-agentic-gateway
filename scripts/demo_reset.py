"""Remet les donnees de demonstration dans leur etat initial.

Execute DANS le conteneur gateway par scripts/demo_reset.sh. Etapes :
1. repere les demandes creees pendant les essais (tout ce qui ne vient pas du jeu synthetique) ;
2. supprime, dans les systemes cibles, les comptes CREES par une arrivee d'essai (un compte
   preexistant modifie par un droit, une mutation ou un depart n'est jamais supprime) : MidPoint (et donc
   OpenLDAP, alimente par MidPoint), Odoo, Keycloak, intranet (sauf avec --sans-cibles) ;
3. supprime ces demandes, leurs circuits d'approbation et leurs analyses de risque ;
4. retire leurs vecteurs de Qdrant ;
5. recharge le jeu synthetique, puis refait la reconciliation et la surveillance de demonstration.

Le journal d'audit n'est jamais modifie (chaine d'empreintes) : la remise a zero y est tracee.
Les comptes de la console et les reglages (fournisseur LLM, circuits, connecteurs) sont gardes.

Options : --simulation (affiche seulement ce qui serait fait), --sans-cibles.
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, "/app")
sys.path.insert(0, str(Path(__file__).resolve().parent))

# Statuts ou une arrivee a pu creer des comptes (APPROVED = execution pas encore lancee : rien cree).
EXECUTED = ("IN_PROGRESS", "SUCCESS", "FAILED", "ROLLED_BACK")


def accounts_to_delete(requests, synthetic_usernames):
    """Comptes crees par une arrivee d'essai, et seulement eux.

    Un droit ponctuel, une mutation ou un depart sur un compte qui existait deja ne rend pas
    ce compte supprimable : seul le suivi de la demande est retire de la gateway.
    """
    created = {r["account_id"] for r in requests
               if r["request_type"] == "joiner" and r["status"] in EXECUTED and r["account_id"]}
    return sorted(created - set(synthetic_usernames))


async def test_requests(session):
    from sqlalchemy import text

    rows = (await session.execute(text(
        "SELECT id::text AS id, request_type, account_id, status::text AS status "
        "FROM provisioning_operations WHERE source_system IS DISTINCT FROM 'synthetic' ORDER BY created_at"
    ))).mappings().all()
    return [dict(r) for r in rows]


async def clean_targets(accounts):
    """Supprime les comptes dans chaque cible ; une cible injoignable est signalee, pas bloquante."""
    from app.services import target_propagation
    from app.services.midpoint_provision_service import get_midpoint_provision_service

    report = {}
    try:
        midpoint = await get_midpoint_provision_service()
        if not await midpoint.is_available():
            raise ConnectionError("MidPoint ne repond pas")
        for account in accounts:
            await midpoint.midpoint.delete_account(account)
        report["midpoint+openldap"] = f"{len(accounts)} compte(s) supprime(s)"
    except Exception as exc:
        report["midpoint+openldap"] = f"ignore ({str(exc).splitlines()[0][:120]})"
    for name, target in target_propagation.default_targets().items():
        done = 0
        try:
            for account in accounts:
                if await target.find(account):
                    await target.delete(account)
                    done += 1
            report[name] = f"{done} compte(s) supprime(s)"
        except target_propagation.UNREACHABLE:
            report[name] = "injoignable : rien supprime"
        except Exception as exc:
            report[name] = f"erreur ({str(exc).splitlines()[0][:120]})"
    return report


async def forget_vectors(ids):
    from qdrant_client import AsyncQdrantClient
    from qdrant_client.models import PointIdsList

    from app.core.config import settings
    from app.core.qdrant_store import REQUEST_COLLECTION

    if not ids:
        return "rien a retirer"
    try:
        client = AsyncQdrantClient(host=settings.QDRANT_HOST, port=settings.QDRANT_PORT, timeout=5)
        if not await client.collection_exists(REQUEST_COLLECTION):
            return "collection absente"
        await client.delete(REQUEST_COLLECTION, points_selector=PointIdsList(points=ids))
        return f"{len(ids)} vecteur(s) retire(s)"
    except Exception as exc:
        return f"ignore ({str(exc).splitlines()[0][:120]})"


async def reset(data_dir: Path, simulate: bool, targets: bool) -> None:
    from sqlalchemy import text

    from app.core.database import async_session
    from app.services.audit_service import ActorType, AuditService, Category

    async with async_session() as session:
        requests = await test_requests(session)
    ids = [r["id"] for r in requests]
    synthetic = [i["username"] for i in json.loads((data_dir / "identities.json").read_text(encoding="utf-8"))]
    accounts = accounts_to_delete(requests, synthetic)
    kept = sorted({r["account_id"] for r in requests if r["account_id"]} - set(accounts))

    print(f"Demandes d'essai : {len(requests)}")
    for r in requests:
        print(f"  {r['status']:<18} {r['request_type'] or '-':<8} {r['account_id']}")
    print("Comptes a supprimer dans les cibles : " + (", ".join(accounts) if accounts else "aucun")
          + ("" if targets else " (ignore : --sans-cibles)"))
    if kept:
        print("Comptes preexistants laisses dans les cibles : " + ", ".join(kept))
    if simulate:
        return

    report = await clean_targets(accounts) if targets and accounts else {}
    for name, outcome in report.items():
        print(f"  {name:<18} {outcome}")

    async with async_session() as session:
        if ids:
            await session.execute(text("DELETE FROM workflow_instances WHERE operation_id = ANY(CAST(:ids AS uuid[]))"),
                                  {"ids": ids})
            await session.execute(text("DELETE FROM provisioning_operations WHERE id = ANY(CAST(:ids AS uuid[]))"),
                                  {"ids": ids})
        await session.commit()
    print(f"Demandes supprimees : {len(ids)} (circuits et analyses de risque compris)")
    print(f"Qdrant : {await forget_vectors(ids)}")

    from demo_setup import extras, main as load_demo

    await load_demo(data_dir)
    await extras(data_dir)

    async with async_session() as session:
        await AuditService(session).record(
            Category.SYSTEM, "demo_reset", actor="demo_reset", actor_type=ActorType.SYSTEM,
            details={"requests_deleted": len(ids), "accounts": accounts, "targets": report},
        )
    print("\nDonnees de demonstration remises a zero.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data", nargs="?", default="/tmp/demo/synthetic")
    parser.add_argument("--simulation", action="store_true")
    parser.add_argument("--sans-cibles", action="store_true")
    args = parser.parse_args()
    if "DATABASE_URL" not in os.environ:
        sys.exit("DATABASE_URL absent : lancer ce script via scripts/demo_reset.sh")
    asyncio.run(reset(Path(args.data), args.simulation, not args.sans_cibles))

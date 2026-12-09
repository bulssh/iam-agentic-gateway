#!/usr/bin/env python3
"""Charge le jeu synthétique (datasets/synthetic) dans la base de la gateway.

Remplit identities, business_roles, identity_entitlements, sod_rules et
l'historique des demandes (provisioning_operations). Le schéma doit exister
(alembic upgrade head). Les comptes orphelins ne sont pas chargés ici : ils
n'existent que dans les systèmes cibles.

Usage :
    DATABASE_URL=postgresql+asyncpg://gateway:$GATEWAY_DB_PASSWORD@localhost:5434/gateway \\
        python scripts/load_synthetic_data.py [--data datasets/synthetic] [--reset]

--reset vide d'abord les tables chargées par ce script (et les données qui en dépendent).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DEFAULT_URL = "postgresql+asyncpg://gateway@localhost:5434/gateway"  # mot de passe : GATEWAY_DB_PASSWORD (.env)
LOADED_TABLES = ["identity_entitlements", "identities", "business_roles", "sod_rules"]


def load(path: Path, name: str):
    return json.loads((path / f"{name}.json").read_text(encoding="utf-8"))


def as_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def as_datetime(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


async def run(data_dir: Path, url: str, reset: bool) -> dict:
    identities = load(data_dir, "identities")
    roles = load(data_dir, "business_roles")
    entitlements = load(data_dir, "entitlements")
    sod_rules = load(data_dir, "sod_rules")
    requests = load(data_dir, "requests")

    engine = create_async_engine(url)
    async with engine.begin() as conn:
        if reset:
            await conn.execute(text("TRUNCATE " + ", ".join(LOADED_TABLES) + " CASCADE"))
            await conn.execute(text("DELETE FROM provisioning_operations WHERE source_system = 'synthetic'"))

        role_ids = {}
        for role in roles:
            row = await conn.execute(text("""
                INSERT INTO business_roles (name, description, sensitivity, entitlements)
                VALUES (:name, :description, :sensitivity, CAST(:entitlements AS JSONB))
                ON CONFLICT (name) DO UPDATE SET sensitivity = EXCLUDED.sensitivity,
                                                 entitlements = EXCLUDED.entitlements
                RETURNING id
            """), {"name": role["name"], "description": f"Service : {role['department'] or 'tous'}",
                   "sensitivity": role["sensitivity"], "entitlements": json.dumps(role["entitlements"])})
            role_ids[role["name"]] = row.scalar_one()

        ids = {}
        for ident in identities:
            row = await conn.execute(text("""
                INSERT INTO identities (employee_id, username, first_name, last_name, email, department,
                                        job_title, status, hire_date, end_date, last_login_at, attributes)
                VALUES (:employee_id, :username, :first_name, :last_name, :email, :department,
                        :job_title, :status, :hire_date, :end_date, :last_login_at, CAST(:attributes AS JSONB))
                ON CONFLICT (employee_id) DO UPDATE SET job_title = EXCLUDED.job_title,
                    status = EXCLUDED.status, end_date = EXCLUDED.end_date,
                    last_login_at = EXCLUDED.last_login_at, attributes = EXCLUDED.attributes
                RETURNING id
            """), {
                **{k: ident[k] for k in ("employee_id", "username", "first_name", "last_name", "email",
                                         "department", "job_title", "status")},
                "hire_date": as_date(ident["hire_date"]),
                "end_date": as_date(ident["end_date"]),
                "last_login_at": as_datetime(ident["last_login_at"]),
                "attributes": json.dumps({"roles": ident["roles"],
                                          "previous_department": ident.get("previous_department")}),
            })
            ids[ident["employee_id"]] = row.scalar_one()

        for ident in identities:
            if ident["manager"]:
                await conn.execute(text("UPDATE identities SET manager_id = :m WHERE id = :i"),
                                   {"m": ids[ident["manager"]], "i": ids[ident["employee_id"]]})

        usernames = {i["employee_id"]: i["username"] for i in identities}
        departments = {i["employee_id"]: i["department"] for i in identities}
        for ent in entitlements:
            await conn.execute(text("""
                INSERT INTO identity_entitlements (identity_id, target_system, account_name, entitlement,
                                                   source, business_role_id)
                VALUES (:identity_id, :target_system, :account_name, :entitlement, 'role', :role_id)
                ON CONFLICT (identity_id, target_system, entitlement) DO NOTHING
            """), {"identity_id": ids[ent["employee_id"]], "target_system": ent["target_system"],
                   "account_name": usernames[ent["employee_id"]], "entitlement": ent["entitlement"],
                   "role_id": role_ids[ent["business_role"]]})

        for rule in sod_rules:
            await conn.execute(text("""
                INSERT INTO sod_rules (name, entitlement_a, entitlement_b, severity, explanation)
                VALUES (:name, :entitlement_a, :entitlement_b, :severity, :explanation)
                ON CONFLICT (name) DO NOTHING
            """), rule)

        for req in requests:
            await conn.execute(text("""
                INSERT INTO provisioning_operations (correlation_id, request_id, operation_type, status,
                    source_system, target_systems, account_id, identity_type, input_attributes,
                    requested_by, request_type, created_at, updated_at, completed_at)
                VALUES (:rid, :rid, 'ASSIGN_ROLE', CAST(:status AS operationstatus), 'synthetic', 'midpoint',
                        :account, 'employee', CAST(:attrs AS JSONB), :account, 'access', :created, :created,
                        :created)
            """), {"rid": req["request_id"], "status": req["outcome"], "account": usernames[req["employee_id"]],
                   "attrs": json.dumps({"requested_role": req["requested_role"], "roles": [req["requested_role"]],
                                        "department": departments[req["employee_id"]],
                                        "justification": req["justification"],
                                        "decision_reason": req["decision_reason"]}, ensure_ascii=False),
                   "created": as_datetime(req["created_at"])})

        counts = {}
        for table in LOADED_TABLES:
            counts[table] = (await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()
        counts["provisioning_operations (synthetic)"] = (await conn.execute(text(
            "SELECT count(*) FROM provisioning_operations WHERE source_system = 'synthetic'"))).scalar_one()
    await engine.dispose()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", default=str(Path(__file__).resolve().parent.parent / "datasets" / "synthetic"))
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    url = os.environ.get("DATABASE_URL", DEFAULT_URL)
    print(json.dumps(asyncio.run(run(Path(args.data), url, args.reset)), ensure_ascii=False))


if __name__ == "__main__":
    main()

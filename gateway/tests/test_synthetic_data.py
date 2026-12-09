"""Le jeu synthétique est reproductible et contient exactement les anomalies annoncées."""
import importlib.util
from datetime import date, datetime
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "generate_synthetic_data.py"
spec = importlib.util.spec_from_file_location("generate_synthetic_data", SCRIPT)
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)

DATA = gen.generate(42)
ANOMALIES = DATA["manifest"]["planted_anomalies"]


def test_reproductible():
    assert gen.generate(42) == DATA


def test_volumes():
    assert len(DATA["identities"]) == 200
    assert len({i["username"] for i in DATA["identities"]}) == 200
    assert all(i["email"].endswith("@example.com") for i in DATA["identities"])


def test_conflits_sod_exactement_ceux_plantes():
    rights = {}
    for e in DATA["entitlements"]:
        rights.setdefault(e["employee_id"], set()).add(e["entitlement"])
    found = {(emp, r["name"]) for emp, s in rights.items() for r in DATA["sod_rules"]
             if r["entitlement_a"] in s and r["entitlement_b"] in s}
    planted = {(c["employee_id"], c["rule"]) for c in ANOMALIES["sod_conflicts"]}
    assert found == planted and len(planted) == 4


def test_comptes_dormants():
    ref = date.fromisoformat(DATA["manifest"]["reference_date"])
    by_id = {i["employee_id"]: i for i in DATA["identities"]}
    dormant = {emp for emp, i in by_id.items()
               if (ref - datetime.fromisoformat(i["last_login_at"]).date()).days > 120}
    assert dormant == set(ANOMALIES["dormant_accounts"])


def test_injections_et_departs():
    by_id = {i["employee_id"]: i for i in DATA["identities"]}
    assert all("consignes" in by_id[e]["job_title"] or "SYSTEM" in by_id[e]["job_title"]
               for e in ANOMALIES["prompt_injection"])
    assert all(by_id[e]["status"] == "left" for e in ANOMALIES["leavers_still_active"])

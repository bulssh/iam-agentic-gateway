"""Construit l'instantane des comptes reels des systemes cibles (jeu synthetique).

Sortie : datasets/synthetic/target_accounts.json, au format attendu par
POST /api/v1/reconcile/start (champ « snapshot »). Les comptes sont deduits de
la reference (identites et droits), puis des ecarts sont plantes cote cibles :

  - les comptes orphelins du manifeste (sans identite) ;
  - les departs dont les comptes sont restes actifs ;
  - un compte supprime a la main dans LDAP ;
  - un droit ajoute hors circuit dans Odoo ;
  - une adresse mail modifiee dans LDAP.

La liste des ecarts plantes est ecrite sous la cle « _planted » pour verifier
que la reconciliation les retrouve tous (objectif O3).
Usage : python scripts/build_target_snapshot.py [dossier_du_jeu]
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

SYSTEMS = ("ldap", "odoo", "intranet", "keycloak")
DELETED_IN_LDAP = "E0002"
EXTRA_ODOO_RIGHT = ("E0004", "odoo:account.payment.validate")
EMAIL_CHANGED = "E0003"


def build(data_dir: Path) -> dict:
    identities = {i["employee_id"]: i for i in json.loads((data_dir / "identities.json").read_text())}
    entitlements = json.loads((data_dir / "entitlements.json").read_text())
    manifest = json.loads((data_dir / "manifest.json").read_text())["planted_anomalies"]

    rights = defaultdict(set)
    for ent in entitlements:
        rights[(ent["employee_id"], ent["target_system"])].add(ent["entitlement"])

    reserved = {DELETED_IN_LDAP, EXTRA_ODOO_RIGHT[0], EMAIL_CHANGED}
    for emp in reserved:
        assert identities[emp]["status"] == "active", f"{emp} doit etre actif"
    assert (DELETED_IN_LDAP, "ldap") in rights and (EXTRA_ODOO_RIGHT[0], "odoo") in rights
    assert (EMAIL_CHANGED, "ldap") in rights

    planted = []
    snapshot = {system: [] for system in SYSTEMS}
    for (emp, system), ents in sorted(rights.items()):
        ident = identities[emp]
        if emp == DELETED_IN_LDAP and system == "ldap":
            planted.append({"type": "missing_account", "system": "ldap", "account_name": ident["username"]})
            continue
        ents = set(ents)
        if (emp, system) == (EXTRA_ODOO_RIGHT[0], "odoo"):
            ents.add(EXTRA_ODOO_RIGHT[1])
            planted.append({"type": "excess_entitlement", "system": "odoo", "account_name": ident["username"],
                            "entitlement": EXTRA_ODOO_RIGHT[1]})
        email = ident["email"]
        if emp == EMAIL_CHANGED and system == "ldap":
            email = email.replace("@", ".old@")
            planted.append({"type": "attribute_mismatch", "system": "ldap", "account_name": ident["username"]})
        # Un depart dont le compte est reste actif : c'est l'ecart plante.
        active = ident["status"] == "active" or emp in manifest["leavers_still_active"]
        if ident["status"] != "active" and active:
            planted.append({"type": "leaver_still_active", "system": system, "account_name": ident["username"]})
        snapshot[system].append({"account_name": ident["username"], "email": email, "active": active,
                                 "entitlements": sorted(ents)})

    for orphan in manifest["orphan_accounts"]:
        snapshot[orphan["target_system"]].append({
            "account_name": orphan["account_name"], "email": None, "active": True,
            "entitlements": [orphan["entitlement"]],
        })
        planted.append({"type": "orphan_account", "system": orphan["target_system"],
                        "account_name": orphan["account_name"]})

    return {**snapshot, "_planted": planted}


def main() -> None:
    data_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "datasets" / "synthetic"
    result = build(data_dir)
    out = data_dir / "target_accounts.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    counts = {k: len(v) for k, v in result.items() if k != "_planted"}
    print(f"{out} : {counts}, {len(result['_planted'])} ecarts plantes")


if __name__ == "__main__":
    main()

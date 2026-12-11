"""Surveillance : identités créées par la passerelle, donc sans matricule (évaluation IA du 11/12).

Le constat affichait « None (FIN) est parti… » et tous les départs sans matricule partageaient
la même empreinte « leaver:None » : un seul constat pour plusieurs personnes.
"""
import asyncio
from datetime import date, datetime, timezone
from types import SimpleNamespace

from app.ai.monitoring import detect_leavers


class Session:
    def __init__(self, rows):
        self.rows = rows

    async def execute(self, *args, **kwargs):
        return SimpleNamespace(all=lambda: self.rows)


def _depart(id_, username, employee_id=None):
    return SimpleNamespace(id=id_, employee_id=employee_id, username=username, department="FIN", status="left",
                           end_date=date(2026, 12, 10), entitlements=3, systems=["ldap", "keycloak", None])


def test_departs_sans_matricule_distincts_et_lisibles():
    rows = [_depart("id-1", "marc.dubois"), _depart("id-2", "lea.fontaine"), _depart("id-3", "x.y", "E0042")]
    found = asyncio.run(detect_leavers(Session(rows), datetime(2026, 12, 11, tzinfo=timezone.utc)))

    assert len({f["fingerprint"] for f in found}) == 3
    assert found[0]["summary"].startswith("identité sans matricule (FIN) est parti le 2026-12-10")
    assert "None" not in found[0]["summary"]
    assert found[2]["fingerprint"] == "leaver:E0042"

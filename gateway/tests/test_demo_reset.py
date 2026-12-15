"""Remise à zéro de la démo : seuls les comptes créés par une arrivée d'essai sont supprimés."""
import importlib.util
from pathlib import Path

import pytest

from app.services import target_propagation


def _module():
    path = Path(__file__).resolve().parents[2] / "scripts" / "demo_reset.py"
    spec = importlib.util.spec_from_file_location("demo_reset_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_seules_les_arrivees_executees_sont_supprimees():
    requests = [
        {"request_type": "joiner", "status": "SUCCESS", "account_id": "elodie.durand"},
        {"request_type": "joiner", "status": "ROLLED_BACK", "account_id": "nina.roux"},
        {"request_type": "joiner", "status": "APPROVED", "account_id": "pas.encore.cree"},
        {"request_type": "joiner", "status": "AWAITING_APPROVAL", "account_id": "en.attente"},
        {"request_type": "access", "status": "SUCCESS", "account_id": "julie.petit"},
        {"request_type": "mover", "status": "SUCCESS", "account_id": "paul.leroy"},
        {"request_type": "leaver", "status": "FAILED", "account_id": "ancien.compte"},
        {"request_type": "joiner", "status": "SUCCESS", "account_id": "laura.petit"},
    ]
    synthetic = ["julie.petit", "paul.leroy", "laura.petit"]
    assert _module().accounts_to_delete(requests, synthetic) == ["elodie.durand", "nina.roux"]


@pytest.mark.asyncio
async def test_profil_leger_ne_requiert_que_l_intranet(monkeypatch):
    monkeypatch.setattr(target_propagation.settings, "LEAVER_PROFILE", "light")
    assert list(await target_propagation.leaver_targets("x")) == ["intranet"]
    monkeypatch.setattr(target_propagation.settings, "LEAVER_PROFILE", "full")
    assert set(await target_propagation.leaver_targets("x")) == {"odoo", "keycloak", "intranet"}

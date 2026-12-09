"""Execution via MidPoint : roles crees a la volee, identites du jeu creees avant un droit (recette du 09/12)."""
import asyncio

import pytest

from app.services.request_service import midpoint_executor


class FakeMidPoint:
    def __init__(self, users=()):
        self.users = set(users)
        self.roles = set()
        self.assigned = []
        self.calls = []

    async def user_exists(self, account_id):
        return account_id in self.users

    async def ensure_role(self, name, description=""):
        self.roles.add(name)
        return f"oid-{name}"

    async def assign_role(self, account_id, role):
        if account_id not in self.users or role not in self.roles:
            raise Exception("absent")
        self.assigned.append((account_id, role))
        return True

    async def remove_role(self, account_id, role):
        self.calls.append(("remove", account_id, role))
        return True

    async def execute(self, request):
        self.calls.append((request.operation.value, request.account_id))
        if request.operation.value == "create":
            self.users.add(request.account_id)
        return {"success": True, "oid": "u-1"}


async def no_desc(names):
    return {}


def run(op, mp, identity=None):
    async def load(username):
        return identity
    return asyncio.run(midpoint_executor(op, service=mp, load_identity=load, role_descriptions=no_desc))


def test_arrivee_cree_l_utilisateur_et_les_roles_absents():
    mp = FakeMidPoint()
    result = run({"request_type": "joiner", "account_id": "elodie.durand",
                  "input_attributes": {"first_name": "Elodie", "last_name": "Durand", "roles": ["employe"]}}, mp)
    assert ("create", "elodie.durand") in mp.calls
    assert mp.assigned == [("elodie.durand", "employe")] and result["assigned_roles"] == ["employe"]


def test_relance_d_une_arrivee_deja_creee_ne_recree_pas():
    mp = FakeMidPoint(users={"elodie.durand"})
    run({"request_type": "joiner", "account_id": "elodie.durand", "input_attributes": {"roles": ["employe"]}}, mp)
    assert ("create", "elodie.durand") not in mp.calls and mp.assigned == [("elodie.durand", "employe")]


def test_droit_pour_une_identite_du_jeu_absente_de_midpoint():
    mp = FakeMidPoint()
    identity = {"username": "paul.leroy", "first_name": "Paul", "last_name": "Leroy", "roles": ["employe"]}
    result = run({"request_type": "access", "account_id": "paul.leroy", "input_attributes": {"roles": ["comptable"]}},
                 mp, identity)
    assert ("create", "paul.leroy") in mp.calls
    assert mp.assigned == [("paul.leroy", "employe"), ("paul.leroy", "comptable")]
    assert result["assigned_roles"] == ["comptable"]


def test_identite_inconnue_partout_refusee():
    with pytest.raises(RuntimeError):
        run({"request_type": "leaver", "account_id": "fantome", "input_attributes": {}}, FakeMidPoint())

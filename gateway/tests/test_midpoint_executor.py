"""Execution via MidPoint : roles ecrits avec leurs groupes LDAP, identites du jeu creees avant un droit,
puis propagation aux applications."""
import asyncio

import pytest

from app.services.request_service import midpoint_executor


class FakeMidPoint:
    def __init__(self, users=()):
        self.users = set(users)
        self.roles = set()
        self.role_groups = {}
        self.assigned = []
        self.calls = []

    async def user_exists(self, account_id):
        return account_id in self.users

    async def ensure_role(self, name, description="", ldap_groups=None):
        self.roles.add(name)
        self.role_groups[name] = ldap_groups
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
        if request.operation.value == "delete":
            self.users.discard(request.account_id)
        return {"success": True, "oid": "u-1"}


ROLES = {
    "employe": {"description": "", "entitlements": ["ldap:grp-employes", "intranet:annuaire.read", "keycloak:user"]},
    "comptable": {"description": "", "entitlements": ["ldap:grp-finance", "odoo:account.invoice.read"]},
}
PROPAGATED = []


async def details(names):
    return {n: ROLES[n] for n in names if n in ROLES}


async def fake_propagate(request_type, account, person, granted, revoked=(), undo=None):
    PROPAGATED.append((request_type, account, sorted(granted), sorted(revoked)))
    return {"odoo": "ok"}


async def ldap_unreachable(account):
    raise ConnectionError("annuaire injoignable")


def run(op, mp, identity=None, ldap_lookup=ldap_unreachable):
    PROPAGATED.clear()

    async def load(username):
        return identity
    return asyncio.run(midpoint_executor(op, service=mp, load_identity=load, role_details=details,
                                         propagate=fake_propagate, ldap_lookup=ldap_lookup))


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


def test_role_ecrit_avec_ses_groupes_ldap_et_droits_applicatifs_propages():
    mp = FakeMidPoint()
    result = run({"request_type": "joiner", "account_id": "elodie.durand",
                  "input_attributes": {"first_name": "Elodie", "roles": ["employe", "comptable"]}}, mp)
    assert mp.role_groups == {"employe": ["grp-employes"], "comptable": ["grp-finance"]}
    assert PROPAGATED == [("joiner", "elodie.durand", ["intranet:annuaire.read", "keycloak:user", "ldap:grp-employes",
                                                       "ldap:grp-finance", "odoo:account.invoice.read"], [])]
    assert result["targets"] == {"odoo": "ok"}


def test_mutation_retire_seulement_les_droits_qui_ne_sont_plus_justifies():
    mp = FakeMidPoint(users={"paul.leroy"})
    identity = {"username": "paul.leroy", "roles": ["employe", "comptable"]}
    run({"request_type": "mover", "account_id": "paul.leroy",
         "input_attributes": {"roles": [], "roles_to_remove": ["comptable"]}}, mp, identity)
    assert PROPAGATED[0][0] == "mover"
    assert PROPAGATED[0][3] == ["ldap:grp-finance", "odoo:account.invoice.read"]


def test_depart_desactive_dans_les_applications():
    mp = FakeMidPoint(users={"paul.leroy"})
    run({"request_type": "leaver", "account_id": "paul.leroy", "input_attributes": {}}, mp,
        {"username": "paul.leroy", "roles": ["employe"]})
    assert ("disable", "paul.leroy") in mp.calls and PROPAGATED == [("leaver", "paul.leroy", [], [])]


@pytest.mark.parametrize("status", ["left", "disabled"])
def test_depart_ne_recree_jamais_une_identite_absente(status):
    from app.services.target_propagation import LeaverIncomplete

    mp = FakeMidPoint()
    account = "paul.leroy"
    identity = {"username": account, "first_name": "Paul", "last_name": "Leroy",
                "status": status, "roles": ["employe"]}
    with pytest.raises(LeaverIncomplete) as err:
        run({"request_type": "leaver", "account_id": account, "input_attributes": {}}, mp, identity)
    assert mp.calls == [] and mp.assigned == []
    assert PROPAGATED == [("leaver", account, [], [])]
    assert "non vérifié" in err.value.report["midpoint"]


def _absent_leaver(in_ldap):
    async def lookup(account):
        return in_ldap
    mp = FakeMidPoint()
    identity = {"username": "paul.leroy", "first_name": "Paul", "last_name": "Leroy",
                "status": "active", "roles": ["employe"]}
    return mp, lambda: run({"request_type": "leaver", "account_id": "paul.leroy", "input_attributes": {}},
                           mp, identity, ldap_lookup=lookup)


def test_depart_absent_de_midpoint_et_de_l_annuaire_reussit_sans_rien_recreer():
    mp, go = _absent_leaver(False)
    result = go()
    assert mp.calls == [] and mp.assigned == []
    assert "midpoint" not in result
    assert result["targets"]["midpoint"] == "compte absent (MidPoint et OpenLDAP)"
    assert PROPAGATED == [("leaver", "paul.leroy", [], [])]


def test_depart_absent_de_midpoint_mais_present_dans_l_annuaire_reste_a_verifier():
    from app.services.target_propagation import LeaverIncomplete

    mp, go = _absent_leaver(True)
    with pytest.raises(LeaverIncomplete) as err:
        go()
    assert mp.calls == []
    assert "présent" in err.value.report["midpoint"]


def test_echec_d_une_cible_defait_midpoint():
    from app.services.request_service import ExecutionRolledBack

    async def refusing(request_type, account, person, granted, revoked=(), undo=None):
        raise RuntimeError("odoo : acces refuse")

    mp = FakeMidPoint()

    async def load(username):
        return None
    with pytest.raises(ExecutionRolledBack) as err:
        asyncio.run(midpoint_executor({"request_type": "joiner", "account_id": "elodie.durand",
                                       "input_attributes": {"roles": ["employe"]}},
                                      service=mp, load_identity=load, role_details=details, propagate=refusing))
    assert ("remove", "elodie.durand", "employe") in mp.calls and ("delete", "elodie.durand") in mp.calls
    assert "elodie.durand" not in mp.users and "odoo : acces refuse" in str(err.value)


def test_annulation_partielle_distingue_refus_exceptions_et_succes():
    from app.services.request_service import ExecutionRolledBack
    from app.services.target_propagation import TargetError

    async def remove_role(account, role):
        return False

    async def undo_odoo():
        return None

    async def undo_keycloak():
        raise TimeoutError("Keycloak injoignable")

    async def propagate_then_fail(request_type, account, person, granted, revoked=(), undo=None):
        undo.extend([("odoo : suppression du compte", undo_odoo),
                     ("keycloak : suppression du compte", undo_keycloak)])
        raise TargetError("intranet", "création refusée")

    mp = FakeMidPoint()
    mp.remove_role = remove_role
    with pytest.raises(ExecutionRolledBack) as err:
        asyncio.run(midpoint_executor(
            {"request_type": "joiner", "account_id": "lea.fontaine", "input_attributes": {"roles": ["employe"]}},
            service=mp, role_details=details, propagate=propagate_then_fail,
        ))

    assert err.value.undone == ["odoo : suppression du compte", "MidPoint : suppression de l’utilisateur"]
    assert err.value.not_undone == ["keycloak : suppression du compte", "MidPoint : retrait du rôle employe"]
    assert str(err.value) == (
        "Échec du provisionnement : intranet : création refusée. "
        "Annulations réussies : odoo : suppression du compte / MidPoint : suppression de l’utilisateur. "
        "Annulations échouées : keycloak : suppression du compte / MidPoint : retrait du rôle employe."
    )


def test_midpoint_injoignable_rien_n_est_tente():
    from app.services.request_service import MidPointUnavailable

    mp = FakeMidPoint()

    async def down():
        return False
    mp.is_available = down
    with pytest.raises(MidPointUnavailable):
        run({"request_type": "joiner", "account_id": "elodie.durand", "input_attributes": {"roles": ["employe"]}}, mp)
    assert mp.calls == [] and PROPAGATED == []


def test_depart_refuse_par_midpoint_n_est_pas_un_succes():
    """Recette du 10/12 : MidPoint renvoie success = False (compte LDAP recree hors MidPoint) ;
    le depart ne doit pas etre marque reussi ni propage aux applications."""
    from app.services.request_service import ExecutionRolledBack

    mp = FakeMidPoint(users={"ines.garnier"})
    original = mp.execute

    async def refusing(request):
        if request.operation.value == "disable":
            mp.calls.append(("disable", request.account_id))
            return {"success": False, "account_id": request.account_id}
        return await original(request)
    mp.execute = refusing
    with pytest.raises(ExecutionRolledBack) as err:
        run({"request_type": "leaver", "account_id": "ines.garnier", "input_attributes": {}}, mp,
            {"username": "ines.garnier", "roles": ["employe"]})
    assert "disable" in str(err.value) and PROPAGATED == []

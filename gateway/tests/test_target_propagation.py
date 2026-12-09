"""Propagation vers Odoo, Keycloak et l'intranet : comptes, droits, departs, systeme injoignable."""
import asyncio

from app.services.target_propagation import propagate, rights_by_system


class FakeTarget:
    def __init__(self, accounts=None, fail=False):
        self.accounts = accounts if accounts is not None else {}
        self.fail = fail

    async def find(self, account):
        if self.fail:
            raise ConnectionError("injoignable")
        return self.accounts.get(account)

    async def create(self, account, person):
        self.accounts[account] = {"active": True, "rights": set()}

    async def set_active(self, account, active):
        self.accounts[account]["active"] = active

    async def grant(self, account, rights):
        self.accounts[account]["rights"] |= rights

    async def revoke(self, account, rights):
        self.accounts[account]["rights"] -= rights


def test_droits_regroupes_par_application():
    assert rights_by_system(["ldap:grp-finance", "odoo:a", "odoo:b", "keycloak:user", "intranet:x"]) == {
        "odoo": {"a", "b"}, "keycloak": {"user"}, "intranet": {"x"}}


def test_arrivee_cree_les_comptes_concernes_seulement():
    odoo, kc, intra = FakeTarget(), FakeTarget(), FakeTarget()
    report = asyncio.run(propagate("joiner", "elodie.durand", {}, ["odoo:account.invoice.read", "ldap:grp-finance"],
                                   targets={"odoo": odoo, "keycloak": kc, "intranet": intra}))
    assert odoo.accounts["elodie.durand"]["rights"] == {"account.invoice.read"}
    assert kc.accounts == {} and intra.accounts == {}
    assert report == {"odoo": "compte cree ; droits : account.invoice.read"}


def test_compte_desactive_reactive_puis_droit_retire():
    odoo = FakeTarget({"paul.leroy": {"active": False, "rights": {"a", "b"}}})
    asyncio.run(propagate("mover", "paul.leroy", {}, ["odoo:c"], ["odoo:a"], targets={"odoo": odoo}))
    assert odoo.accounts["paul.leroy"] == {"active": True, "rights": {"b", "c"}}


def test_depart_desactive_partout_ou_le_compte_existe():
    odoo = FakeTarget({"paul.leroy": {"active": True, "rights": set()}})
    kc = FakeTarget()
    report = asyncio.run(propagate("leaver", "paul.leroy", {}, [], targets={"odoo": odoo, "keycloak": kc}))
    assert odoo.accounts["paul.leroy"]["active"] is False
    assert report == {"odoo": "compte desactive"}


def test_systeme_injoignable_signale_sans_faire_echouer():
    report = asyncio.run(propagate("joiner", "elodie.durand", {}, ["keycloak:user"],
                                   targets={"keycloak": FakeTarget(fail=True)}))
    assert report["keycloak"].startswith("non applique")

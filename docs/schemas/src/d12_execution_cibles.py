from svgkit import Diagram, Seq


def build():
    d = Diagram(960, 0)
    s = Seq(d, [
        ("app", 65, "Approbateur", ["dernier niveau"], "human"),
        ("api", 205, "Gateway", ["exécution"], "ui"),
        ("pg", 340, "PostgreSQL", ["demandes, audit"], "data"),
        ("mp", 480, "MidPoint 4.4", ["hub IGA"], "hub"),
        ("ldap", 615, "OpenLDAP", ["ou=users, grp-*"], "hub"),
        ("apps", 760, "Odoo, Keycloak", ["et intranet"], "hub"),
        ("sch", 895, "Planificateur", ["toutes les 5 min"], "svc"),
    ])
    s.msg("app", "api", "approuve (dernier niveau)")
    s.msg("api", "api", "arrêt d'urgence actif ?\nsi oui : reste APPROVED")
    s.msg("api", "pg", "statut IN_PROGRESS")
    s.msg("api", "mp", "MidPoint répond ?")

    top = s.gap(10)
    s.gap(22)
    s.msg("api", "mp", "utilisateur créé si absent,\nrôle écrit avec inducement LDAP")
    s.msg("mp", "ldap", "compte uid=…,ou=users\n+ groupes grp-* du rôle")
    s.msg("api", "apps", "propagation des droits odoo:*, keycloak:*,\nintranet:* : compte, droits, désactivation")
    s.msg("api", "api", "chaque étape réussie\nempile son annulation")
    s.msg("api", "pg", "SUCCESS, résultat par système,\naudit (acteur system)")
    split1 = s.gap(6)
    s.gap(20)
    s.msg("api", "apps", "étape refusée par une cible joignable", dashed=True)
    s.msg("api", "mp", "annulation dans l'ordre inverse :\ndroits retirés, comptes supprimés,\nrôles retirés, compte réactivé")
    s.msg("api", "pg", "ROLLED_BACK : étapes défaites\net étapes non défaites listées")
    split2 = s.gap(6)
    s.gap(20)
    s.msg("api", "pg", "reste APPROVED : « MidPoint\ninjoignable : exécution reportée »")
    s.msg("sch", "api", "relance les demandes reportées", dashed=True)
    bottom = s.gap(6)
    s.frame(130, top, 955, bottom, "alt", "[MidPoint répond et toutes les étapes passent]",
            splits=[(split1, "[une cible refuse une étape]"), (split2, "[MidPoint injoignable : rien n'est écrit]")])
    s.gap(6)
    s.note(20, 560, ["Une cible arrêtée (profil léger) est signalée « non raccordée » sans",
                     "faire échouer la demande. Au démarrage, init_targets.sh prépare les",
                     "cibles : branches et groupes LDAP, ressource MidPoint, base Odoo,",
                     "realm Keycloak."])
    return s.finish()

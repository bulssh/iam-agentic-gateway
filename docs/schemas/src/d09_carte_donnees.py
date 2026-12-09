from svgkit import Diagram


def build():
    d = Diagram(960, 600)
    d.group(10, 10, 940, 210, "Données de la gateway", kind="band")
    ds = d.box(24, 44, 160, 160, "Jeu synthétique", ["_fichiers JSON, CSV_", "200 identités,", "300 demandes,",
                                                      "anomalies plantées,", "instantané des cibles"],
               kind="ext", size=11.5)
    pg = d.box(214, 44, 330, 160, "PostgreSQL gateway", [
        "_relationnel + JSONB · source de vérité_",
        "Relationnel : identités, droits, rôles, SoD,",
        "demandes, circuits, écarts, comptes console",
        "JSONB : attributs, faits d'analyse, étapes",
        "d'agent, plans, détails d'audit",
        "Ajout seul : audit_logs chaîné (SHA-256)"], kind="data", size=11.5)
    qd = d.box(606, 44, 176, 160, "Qdrant", ["_vectoriel, 384 dimensions_", "collections", "access_requests et",
                                             "audit_logs ;", "recherche par le sens,", "reconstructible"],
               kind="ia", size=11.5)
    rd = d.box(798, 44, 138, 160, "Redis", ["_clé-valeur en mémoire_", "cache,", "non critique"],
               kind="svc", size=11.5)
    d.arrow([ds.r(), pg.l()], "chargement", at=(199, 108))
    d.arrow([pg.r(), qd.l()], "embeddings\nlocaux", at=(575, 92))

    mp = d.box(290, 262, 380, 84, "Référentiel MidPoint (PostgreSQL MidPoint)", [
        "_objets IGA_", "utilisateurs, rôles, ressources, tâches de synchronisation"], kind="hub", size=11.5)
    d.arrow([(pg.cx, pg["y"] + pg["h"]), (pg.cx, mp["y"])], "demandes approuvées (REST)", at=(pg.cx, 240))

    d.group(10, 372, 940, 176, "Systèmes cibles", kind="band")
    t = [
        ("OpenLDAP", ["_hiérarchique (arbre DN)_", "dc=example,dc=com", "ou=people · ou=groups"]),
        ("Odoo 17", ["_relationnel ERP_", "utilisateurs et groupes", "applicatifs"]),
        ("Intranet", ["_relationnel PostgreSQL_", "comptes et droits", "applicatifs"]),
        ("Keycloak 23", ["_annuaire SSO (realm)_", "utilisateurs, rôles", "de royaume"]),
    ]
    tb = [d.box(24 + i * 230, 434, 210, 98, n, l, kind="hub", size=11.5) for i, (n, l) in enumerate(t)]
    d.arrow([mp.b(), (mp.cx, 410)], head=False)
    d.label(mp.cx + 70, 398, "provisionnement")
    for b in tb:
        d.arrow([(mp.cx, 410), (b.cx, 410), b.t()])
    d.arrow([(tb[-1]["x"] + tb[-1]["w"], 483), (944, 483), (944, 232), (520, 232), (520, pg["y"] + pg["h"])],
            dashed=True)
    d.label(800, 232, "lecture des comptes réels (réconciliation)")
    d.text(14, 572, "Seule PostgreSQL gateway fait foi : Qdrant se reconstruit depuis elle, Redis peut être vidé, "
                    "et les cibles sont comparées au miroir des identités.", 11, "start", color="#4B5563",
           italic=True)
    d.text(14, 588, "Aucun nom ni email n'est envoyé au fournisseur LLM : seuls des faits numérotés et minimisés "
                    "quittent la gateway.", 11, "start", color="#4B5563", italic=True)
    return d

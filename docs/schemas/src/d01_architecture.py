from svgkit import Diagram


def build():
    d = Diagram(960, 1010)
    W = 960
    # Bande 1 : utilisateurs
    users = d.pill(250, 14, 460, 54, "Utilisateurs de la console",
                   ["admin · ingénieur IAM · manager · RH · auditeur"], kind="ext")

    # Bande 2 : présentation
    d.group(14, 92, W - 28, 100, "PRÉSENTATION")
    console = d.box(200, 108, 560, 72, "Console web React + Vite (nginx, port 3000)",
                    ["Tableau de bord · Workflows · Identités · Réconciliation · Audit",
                     "Surveillance · Copilote · Règles d'attributs · Réglages IA"], kind="ui")

    # Bande 3 : API
    d.group(14, 214, W - 28, 386, "API : GATEWAY FASTAPI (PORT 8000)")
    sec = d.box(34, 248, W - 68, 40, "",
                ["Sécurité transverse : JWT 15 min · RBAC 6 rôles · X-Request-ID · arrêt d'urgence · liste blanche des outils IA"],
                kind="plain", size=12.5)
    gs = d.group(34, 304, 440, 280, "Services métier", kind="sub")
    gi = d.group(486, 304, 440, 280, "Module IA : propose, ne décide jamais", kind="sub")
    bw, bh = 200, 64
    svc = [
        ("Demandes et circuit", ["d'approbation (JML)"]),
        ("Miroir des identités", ["identités, droits, rôles"]),
        ("Réconciliation", ["7 types d'écart, gravité"]),
        ("Audit en ajout seul", ["chaîne SHA-256 vérifiable"]),
        ("Règles d'attributs", ["Jinja2 en bac à sable"]),
        ("Planificateur", ["expirations, purges, nuit,", "santé des connecteurs"]),
    ]
    for i, (t, l) in enumerate(svc):
        r, c = divmod(i, 2)
        d.box(50 + c * 212, 338 + r * 80, bw, bh, t, l, kind="svc")
    ia = [
        ("Niveau 0 : fondations", ["client LLM (format OpenAI),", "quota, embeddings locaux"]),
        ("Niveau 1 : conseiller", ["score de risque et", "justification par demande"]),
        ("Niveau 2 : surveillant", ["constats de la nuit", "classés par priorité"]),
        ("Niveau 3 : enquêteur", ["copilote, outils en lecture,", "plan validé par un humain"]),
    ]
    for i, (t, l) in enumerate(ia):
        r, c = divmod(i, 2)
        d.box(502 + c * 212, 338 + r * 120, bw, 100, t, l, kind="ia")

    # Bande 4 : données
    d.group(14, 622, W - 28, 140, "DONNÉES")
    redis = d.cyl(60, 652, 160, 90, "Redis", ["cache"], kind="data")
    pg = d.cyl(330, 652, 220, 90, "PostgreSQL gateway", ["relationnel + JSONB,", "source de vérité"], kind="data")
    qd = d.cyl(590, 652, 160, 90, "Qdrant", ["vecteurs 384 dim.,", "reconstructible"], kind="data")
    llm = d.pill(772, 660, 160, 76, "Fournisseur LLM", ["Groq 120b + 20b (fond)", "ou Ollama local"], kind="ext", size=12)

    # Bande 5 : gouvernance et cibles
    d.group(14, 784, W - 28, 212, "GOUVERNANCE ET SYSTÈMES CIBLES", label_pos="tr")
    mp = d.box(40, 826, 200, 58, "MidPoint 4.4", ["hub IGA, rôles avec inducement"], kind="hub", size=11.5)
    mpdb = d.cyl(262, 822, 120, 66, "PostgreSQL", ["MidPoint"], kind="data", size=11.5, tsize=12.5)
    ldap = d.box(40, 924, 200, 56, "OpenLDAP", ["annuaire, groupes grp-*"], kind="hub", size=11.5)
    tx = [420, 600, 780]
    names = [("Odoo 17", ["ERP (XML-RPC)"]), ("Intranet", ["PostgreSQL (SQL)"]), ("Keycloak 23", ["SSO (API d'admin)"])]
    targets = [d.box(x, 924, 160, 56, n, l, kind="hub", size=11.5) for x, (n, l) in zip(tx, names)]

    # Liens
    d.arrow([users.b(), console.t()], "HTTPS")
    d.arrow([console.b(), sec.t()], "REST /api/v1 + jeton JWT")
    d.arrow([(254, gs["y"] + gs["h"]), (254, 640), (440, 640), (440, 652)], head=True)
    d.arrow([(706, gi["y"] + gi["h"]), (706, 640), (480, 640), (480, 652)])
    d.arrow([(670, gi["y"] + gi["h"]), (670, 652)])
    d.arrow([(852, gi["y"] + gi["h"]), (852, 660)], "faits minimisés", at=(852, 612))
    d.arrow([(140, gs["y"] + gs["h"]), (140, 652)], dashed=True)
    # Demandes -> MidPoint puis propagation directe (passe entre Redis et PostgreSQL)
    d.arrow([(275, gs["y"] + gs["h"]), (275, 806), (140, 806), (140, 826)])
    d.label(275, 712, "exécution après\napprobation")
    d.arrow([mp.r(), (mpdb["x"], mp.cy)], head=False)
    d.arrow([mp.b(), ldap.t()])
    d.label(150, 904, "connecteur LDAP", anchor="start")
    d.arrow([(275, 806), (680, 806), (680, 902)], head=False)
    d.arrow([(500, 902), (860, 902)], head=False)
    for t in targets:
        d.arrow([(t.cx, 902), (t.cx, t["y"])])
    d.label(680, 852, "propagation par la gateway\n(droits odoo:*, intranet:*, keycloak:*)")
    # Réconciliation : lecture directe des comptes
    d.arrow([(50, 466), (21, 466), (21, 952), (40, 952)], dashed=True)
    d.label(254, 950, "réconciliation :\nlecture directe des\ncomptes de chaque cible", anchor="start")
    return d

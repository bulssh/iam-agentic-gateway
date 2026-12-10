from svgkit import Diagram


def build():
    d = Diagram(960, 725)
    s = [
        ("1. Saisie", ["console, API ou plan", "du copilote validé"], "human"),
        ("2. Attributs calculés", ["règles d'attributs", "(arrivées seulement)"], "svc"),
        ("3. Contrôles", ["miroir des identités, rôles", "connus, 1 demande en cours"], "svc"),
        ("4. Enregistrement", ["statut AWAITING_APPROVAL,", "instance ouverte, audit"], "svc"),
    ]
    xs = [20, 260, 500, 740]
    bx = [d.box(x, 20, 200, 70, t, l, kind=k) for x, (t, l, k) in zip(xs, s)]
    for a, b in zip(bx, bx[1:]):
        d.arrow([a.r(), b.l()])

    g = d.group(20, 120, 680, 310, "Circuit selon le type (niveau, rôle requis, délai)", kind="band")
    rows = [
        ("Arrivée", "joiner", [("Manager", "48 h"), ("Responsable RH", "48 h")]),
        ("Mutation", "mover", [("Manager", "48 h"), ("Responsable RH", "48 h")]),
        ("Départ", "leaver", [("Responsable RH", "24 h")]),
        ("Droit ponctuel", "access", [("Manager", "48 h")]),
    ]
    bus = 670
    ys = []
    for i, (fr, en, levels) in enumerate(rows):
        y = 160 + i * 66
        t = d.box(40, y, 150, 50, fr, [f"({en})"], kind="plain")
        prev = t
        for j, (role, delay) in enumerate(levels):
            lv = d.box(230 + j * 235, y, 186, 50, f"Niveau {j + 1} : {role}", [f"délai {delay}"], kind="human",
                       size=11.5, tsize=12.5)
            d.arrow([prev.r(), lv.l()])
            prev = lv
        d.arrow([prev.r(), (bus, prev.cy)], head=False)
        ys.append(prev.cy)
    d.arrow([(bus, min(ys)), (bus, max(ys))], head=False)
    d.arrow([bx[3].b(-60), (bx[3].cx - 60, 106), (355, 106), (355, 120)])

    ia = d.box(740, 130, 200, 96, "Analyse de risque IA", ["tâche de fond à la création,", "visible par chaque",
                                                         "approbateur ; ne fait jamais", "avancer la demande"],
               kind="ia", size=11.5, tsize=12.5)
    d.arrow([bx[3].b(60), (bx[3].cx + 60, ia["y"])], dashed=True)
    d.arrow([(ia["x"], 150), (700, 150)], dashed=True)
    ap = d.box(740, 256, 200, 50, "APPROVED", ["dernier niveau approuvé"], kind="ok", size=11.5)
    d.arrow([(bus, ap.cy), ap.l()], "approuve", at=(705, ap.cy - 14))
    rj = d.box(740, 336, 200, 84, "REJECTED", ["refus motivé, annulation", "ou délai dépassé : jamais",
                                               "d'approbation implicite"], kind="ko", size=11.5)
    d.arrow([(700, 390), (rj["x"], 390)], "refuse", at=(718, 376))

    dm = d.diamond(828, 520, 206, 112, ["Arrêt d'urgence", "ou MidPoint", "injoignable ?"], kind="plain")
    d.arrow([(940, ap.cy), (952, ap.cy), (952, 520), (dm["x"] + dm["w"], 520)])
    ex = d.box(420, 487, 270, 66, "Exécution : MidPoint puis cibles", ["identité et rôles, donc compte LDAP,",
                                                                     "puis Odoo, Keycloak et intranet"],
               kind="hub", size=11.5)
    d.arrow([(dm["x"], 520), ex.r()], "non", at=(708, 508))
    wait = d.box(790, 610, 150, 62, "Reste APPROVED", ["exécutée à la reprise,", "relance auto 5 min"],
                 kind="warn", size=11.5)
    d.arrow([dm.b(), (dm.cx, 590), (wait.cx, 590), wait.t()], "oui", at=(dm.cx + 22, 590))
    su = d.box(412, 610, 118, 62, "SUCCESS", ["miroir des", "identités à jour"], kind="ok", size=11.5)
    rb = d.box(540, 610, 130, 62, "ROLLED_BACK", ["étapes annulées,", "relance possible"], kind="ko", size=11.5)
    fa = d.box(680, 610, 100, 62, "FAILED", ["relance", "possible"], kind="ko", size=11.5)
    d.arrow([ex.b(-90), (ex.cx - 90, 584), (su.cx, 584), su.t()])
    d.arrow([ex.b(10), (ex.cx + 10, 584), (rb.cx, 584), rb.t()])
    d.arrow([ex.b(110), (ex.cx + 110, 584), (fa.cx, 584), fa.t()])

    d.group(20, 460, 380, 250, "Règles du circuit", kind="sub")
    rules = ["Quatre yeux : le demandeur ne valide jamais", "sa propre demande.",
             "Au niveau Manager, seul le manager de la", "personne concernée décide.",
             "Chaque décision est liée au compte", "authentifié et tracée dans l'audit.",
             "Aucun email : la file d'attente de chaque", "approbateur est dans la console.",
             "Étape refusée par une cible : ce qui a été", "fait est défait dans l'ordre inverse.",
             "Départ : comptes désactivés le jour même,", "supprimés après 30 jours."]
    y = 506
    for i, r in enumerate(rules):
        if i % 2 == 0:
            d.text(36, y, "•", 12.5, "start", "bold")
        d.text(50, y, r, 12, "start")
        y += 16 if i % 2 == 0 else 20
    return d

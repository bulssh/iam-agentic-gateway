from svgkit import Diagram


def build():
    d = Diagram(960, 560)
    trig = d.pill(20, 14, 600, 46, "Déclenchement", ["chaque nuit à 4 h (planificateur) ou bouton « Lancer maintenant »"],
                  kind="ext", size=12)
    d.group(20, 80, 270, 466, "1. Règles déterministes", kind="band")
    det = [("Comptes dormants", ["aucune connexion depuis N jours"]),
           ("Conflits SoD en place", ["droits incompatibles détenus"]),
           ("Cumul de droits", ["droits gardés d'un ancien poste"]),
           ("Départs encore actifs", ["départ porteur de droits"]),
           ("Anomalies de l'audit", ["rafales d'échecs, nuit, masse,", "chaîne d'intégrité rompue"]),
           ("Écarts de réconciliation", ["ouverts au dernier passage"])]
    boxes = []
    y = 116
    for t, l in det:
        h = 46 if len(l) == 1 else 60
        boxes.append(d.box(36, y, 238, h, t, l, kind="svc", size=11.5, tsize=12.5))
        y += h + 12
    src = d.cyl(330, 400, 180, 90, "PostgreSQL", ["identités, droits, SoD,", "audit, écarts"], size=11.5)
    d.arrow([(src["x"], src.cy), (290, src.cy)], "lecture", at=(310, src.cy - 14))
    d.arrow([(trig.cx - 160, trig["y"] + trig["h"]), (trig.cx - 160, 80)])

    c = d.box(330, 116, 180, 150, "2. Constats", ["gravité et priorité de", "base fixées par les règles",
                                                  "", "empreinte stable :", "écarté reste écarté,",
                                                  "disparu passe à résolu"], kind="svc", size=11.5)
    d.arrow([(290, 190), c.l()])
    m = d.box(550, 116, 190, 150, "3. Classement IA", ["données minimisées :", "identifiant, service, nature",
                                                       "", "modèle léger (45 s d'attente) :", "priorité et explication,",
                                                       "jamais sous les règles"], kind="ia", size=11.5)
    d.arrow([c.r(), m.l()])
    dg = d.box(550, 296, 190, 70, "Sans modèle", ["priorités des règles,", "explications par le code"],
               kind="warn", size=11.5)
    d.arrow([(m.cx, m["y"] + m["h"]), dg.t()], dashed=True, head=True)
    r = d.box(780, 116, 160, 150, "4. Rapport priorisé", ["écran Surveillance,", "table findings,", "résumé de la nuit",
                                                          "", "l'agent ne corrige", "rien lui-même"],
              kind="ui", size=11.5)
    d.arrow([m.r(), r.l()])

    d.group(550, 396, 390, 150, "5. Décision humaine sur chaque constat", kind="sub")
    a1 = d.box(566, 432, 112, 98, "Écarter", ["commentaire", "obligatoire,", "tracé"], kind="plain", size=11)
    a2 = d.box(690, 432, 118, 98, "Lancer l'action", ["demande", "ordinaire, circuit", "d'approbation"],
               kind="human", size=11, tsize=12)
    a3 = d.box(820, 432, 106, 98, "Enquêter", ["copilote :", "plan à", "valider"], kind="ia", size=11)
    d.arrow([r.b(), (r.cx, 396)])
    return d

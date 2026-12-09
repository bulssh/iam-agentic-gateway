from svgkit import Diagram


def build():
    d = Diagram(960, 330)
    d.mid.append('<circle cx="30" cy="110" r="9" fill="#374151"/>')
    aw = d.box(80, 85, 200, 50, "AWAITING_APPROVAL", ["en attente d'un niveau"], kind="human", size=11.5)
    ap = d.box(380, 85, 160, 50, "APPROVED", ["circuit terminé"], kind="ok", size=11.5)
    ip = d.box(610, 85, 150, 50, "IN_PROGRESS", ["envoi à MidPoint"], kind="svc", size=11.5)
    su = d.box(820, 20, 120, 50, "SUCCESS", ["état final"], kind="ok", size=11.5)
    fa = d.box(820, 150, 120, 50, "FAILED", ["à relancer"], kind="ko", size=11.5)
    rj = d.box(80, 240, 200, 56, "REJECTED", ["état final"], kind="ko", size=11.5)
    note = d.box(360, 210, 230, 84, "", ["Arrêt d'urgence actif : la demande",
                                         "reste APPROVED et s'exécute à la", "reprise du provisionnement.",
                                         "_Statuts de provisioning_operations_"], kind="note", size=11.5)

    d.arrow([(39, 110), aw.l()], "création", at=(58, 92))
    d.arrow([(aw.cx - 40, aw["y"]), (aw.cx - 40, 58), (aw.cx + 40, 58), (aw.cx + 40, aw["y"])],
            "niveau approuvé, niveau suivant", at=(aw.cx, 58))
    d.arrow([aw.r(), ap.l()], "dernier niveau\napprouvé", at=(330, 110))
    d.arrow([ap.r(), ip.l()], "exécution", at=(575, 96))
    d.arrow([(ip["x"] + ip["w"], ip.cy - 12), (790, ip.cy - 12), (790, su.cy), su.l()], "appliqué", at=(790, 60))
    d.arrow([(ip["x"] + ip["w"], ip.cy + 12), (782, ip.cy + 12), (782, fa.cy - 10), (fa["x"], fa.cy - 10)])
    d.arrow([(fa["x"], fa.cy + 12), (700, fa.cy + 12), (700, ip["y"] + ip["h"])], "relance par un humain",
            at=(745, 186))
    d.label(800, 130, "erreur")
    d.arrow([aw.b(), rj.t()], "refus motivé · annulation ·\ndélai dépassé", at=(aw.cx, 188))
    d.arrow([(ap.cx, ap["y"] + ap["h"]), (ap.cx, note["y"])], dashed=True, head=False)
    return d

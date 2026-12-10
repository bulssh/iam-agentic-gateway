from svgkit import Diagram


def build():
    d = Diagram(960, 360)
    d.mid.append('<circle cx="30" cy="130" r="9" fill="#374151"/>')
    aw = d.box(80, 105, 200, 50, "AWAITING_APPROVAL", ["en attente d'un niveau"], kind="human", size=11.5)
    ap = d.box(370, 105, 160, 50, "APPROVED", ["circuit terminé"], kind="ok", size=11.5)
    ip = d.box(600, 105, 150, 50, "IN_PROGRESS", ["MidPoint puis cibles"], kind="svc", size=11.5)
    su = d.box(820, 20, 125, 50, "SUCCESS", ["état final"], kind="ok", size=11.5)
    fa = d.box(820, 140, 125, 50, "FAILED", ["à relancer"], kind="ko", size=11.5)
    rb = d.box(820, 250, 125, 56, "ROLLED_BACK", ["étapes annulées,", "à relancer"], kind="ko", size=11.5)
    rj = d.box(80, 260, 200, 56, "REJECTED", ["état final"], kind="ko", size=11.5)
    note = d.box(330, 230, 260, 100, "", ["Arrêt d'urgence actif ou MidPoint",
                                          "injoignable : rien n'est écrit, la",
                                          "demande reste APPROVED ; relance",
                                          "automatique toutes les 5 minutes.",
                                          "_Statuts de provisioning_operations_"], kind="note", size=11.5)

    d.arrow([(39, 130), aw.l()], "création", at=(58, 112))
    d.arrow([(aw.cx - 40, aw["y"]), (aw.cx - 40, 72), (aw.cx + 40, 72), (aw.cx + 40, aw["y"])],
            "niveau approuvé, niveau suivant", at=(aw.cx, 72))
    d.arrow([aw.r(), ap.l()], "dernier niveau\napprouvé", at=(325, 130))
    d.arrow([ap.r(), ip.l()], "exécution", at=(565, 116))
    d.arrow([(ip.cx, ip["y"]), (ip.cx, 72), (ap.cx, 72), (ap.cx, ap["y"])], "MidPoint injoignable :\nreportée",
            at=(ip.cx - 50, 60), dashed=True)
    d.arrow([(ip["x"] + ip["w"], ip.cy - 12), (790, ip.cy - 12), (790, su.cy), su.l()], "appliqué", at=(790, 75))
    d.arrow([(ip["x"] + ip["w"], ip.cy), (800, ip.cy), (800, fa.cy + 5), (fa["x"], fa.cy + 5)], "erreur",
            at=(800, 152))
    d.arrow([(ip["x"] + ip["w"], ip.cy + 12), (765, ip.cy + 12), (765, rb.cy), (rb["x"], rb.cy)])
    d.label(765, 222, "étape refusée\npar une cible")
    d.arrow([(fa["x"] + fa["w"], fa.cy + 10), (953, fa.cy + 10), (953, 340), (ip.cx, 340),
             (ip.cx, ip["y"] + ip["h"])])
    d.arrow([(rb.cx, rb["y"] + rb["h"]), (rb.cx, 340)], head=False)
    d.label(ip.cx, 300, "relance par\nun humain")
    d.arrow([aw.b(), rj.t()], "refus motivé · annulation ·\ndélai dépassé", at=(aw.cx, 208))
    d.arrow([(ap.cx, ap["y"] + ap["h"]), (ap.cx, note["y"])], dashed=True, head=False)
    return d

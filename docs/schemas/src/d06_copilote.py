from svgkit import Diagram


def build():
    d = Diagram(960, 770)
    u = d.pill(20, 14, 580, 58, "Personne servie : écran Copilote",
               ["« Marie Durand arrive lundi en compta, même accès que Laura Petit »"], kind="human")
    prep = d.box(20, 96, 580, 52, "Préparation",
                 ["outils filtrés selon les droits de la personne servie · enquête ouverte (agent_runs)"])
    d.arrow([u.b(), prep.t()])

    d.group(20, 172, 580, 292, "Boucle bornée : 6 étapes et 150 secondes au plus", kind="band", label_pos="tr")
    a = d.box(44, 208, 236, 60, "Le modèle choisit un outil", ["tool calling, 4 appels par tour"], kind="ia")
    b = d.diamond(450, 238, 230, 72, ["Outil dans la liste", "blanche et autorisé ?"])
    c = d.box(330, 300, 250, 60, "Exécution de l'outil", ["lecture seule, aucune écriture"], kind="svc")
    e = d.box(44, 300, 236, 60, "Résultat rendu au modèle", ["comme donnée : texte suspect", "signalé, jamais obéi"],
              kind="svc", size=11.5)
    au = d.box(44, 384, 536, 54, "", ["Chaque appel est tracé : agent_tool_call, acteur ai-agent,",
                                       "pour le compte de la personne servie"], kind="note", size=12)
    d.arrow([(a.cx, prep["y"] + prep["h"]), a.t()])
    d.arrow([a.r(), (b["x"], b.cy)])
    d.arrow([b.b(), (b.cx, c["y"])], "oui", at=(b.cx + 16, 288))
    d.arrow([c.l(), e.r()])
    d.arrow([(e.cx + 40, e["y"]), (a.cx + 40, a["y"] + a["h"])])
    d.arrow([(c.cx + 60, c["y"] + c["h"]), (c.cx + 60, au["y"])], dashed=True)
    ko = d.box(640, 208, 300, 60, "Refusé et journalisé", ["outil inconnu ou hors des droits"], kind="ko")
    d.arrow([(b["x"] + b["w"], b.cy), (ko["x"], b.cy)], "non", at=(612, 224))

    tools = d.group(640, 292, 300, 330, "Liste blanche (10 outils)", kind="sub")
    items = [("find_identities", "chercher une identité"), ("get_identity", "fiche d'une identité"),
             ("list_accounts_and_roles", "comptes et rôles"), ("compare_with_peers", "comparer aux collègues"),
             ("check_sod_rules", "conflits SoD"), ("find_similar_requests", "demandes passées"),
             ("search_audit", "journal d'audit"), ("get_findings", "constats de la nuit"),
             ("list_business_roles", "rôles métier")]
    y = 336
    for name, desc in items:
        d.text(656, y, name, 11.5, "start", "bold")
        d.text(656, y + 13, desc, 11, "start", color="#4B5563")
        y += 28
    d.text(656, y + 2, "propose_action", 11.5, "start", "bold", color="#6B4FA0")
    d.text(656, y + 15, "ajoute une action au plan, sans effet", 11, "start", color="#6B4FA0")

    d.arrow([a.l(), (30, a.cy), (30, 492)], "fin : plus d'outil\ndemandé ou limite", at=(92, 478))
    concl = d.box(20, 492, 580, 58, "Conclusion en JSON strict validée par le code",
                  ["modèle léger · faits cités vérifiés · score des règles pour chaque action"], kind="ia")
    plan = d.box(20, 574, 580, 54, "Plan proposé (action_plans, statut proposed)",
                 ["actions, conclusion, points d'attention : aucun effet sur les comptes"], kind="svc")
    d.arrow([concl.b(), plan.t()])
    v = d.diamond(310, 690, 250, 80, ["Validation humaine", "(demandeur ou admin)"], kind="plain")
    d.arrow([plan.b(), (310, v["y"])])
    rj = d.box(20, 664, 140, 52, "Plan rejeté", ["statut rejected"], kind="ko", size=11.5)
    d.arrow([(v["x"], 690), rj.r()], "refuse", at=(170, 676))
    ok = d.box(460, 650, 250, 80, "Plan validé", ["actions retirables avant validation ;",
                                                  "chacune ouvre une demande ordinaire",
                                                  "soumise au circuit d'approbation"], kind="ok", size=11.5)
    d.arrow([(v["x"] + v["w"], 690), ok.l()], "valide", at=(445, 676))
    d.box(730, 640, 210, 100, "Sans modèle ou quota", ["20 s d'attente au plus, puis", "les règles terminent l'enquête", "et proposent l'action"], kind="warn", size=11.5)
    return d

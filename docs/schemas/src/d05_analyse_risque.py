from svgkit import Diagram, Seq


def build():
    d = Diagram(960, 0)
    s = Seq(d, [
        ("dem", 65, "Demandeur", ["console"], "human"),
        ("api", 200, "API gateway", ["RequestService"], "ui"),
        ("pg", 335, "PostgreSQL", ["demandes, audit"], "data"),
        ("risk", 480, "Analyse de", ["risque (fond)"], "ia"),
        ("qd", 615, "Qdrant", ["demandes"], "data"),
        ("llm", 755, "Client LLM", ["modèle léger, quota"], "ia"),
        ("prov", 892, "Fournisseur", ["Groq ou Ollama"], "ext"),
    ])
    s.msg("dem", "api", "POST /requests")
    s.msg("api", "pg", "demande + instance\n(AWAITING_APPROVAL)")
    s.msg("api", "dem", "201 : demande créée", dashed=True)
    s.msg("api", "risk", "lance l'analyse en tâche de fond")
    s.msg("risk", "qd", "indexe la demande (embedding local)")
    s.msg("risk", "pg", "faits : rôles, sensibilité,\nSoD, collègues, historique")
    s.msg("risk", "qd", "demandes semblables")
    s.msg("risk", "risk", "score des règles et plancher\n85 SoD critique · 75 SoD · 50 injection")

    top = s.gap(10)
    s.gap(22)
    s.msg("risk", "llm", "faits F1..Fn, sans nom ni email")
    s.msg("llm", "prov", "JSON strict ; quota par\nmodèle : attente 20 s max")
    s.msg("prov", "llm", "score, justification,\nfaits cités", dashed=True)
    s.msg("llm", "risk", "sortie validée (Pydantic)", dashed=True)
    s.msg("risk", "risk", "score final = max(modèle, plancher)\nfaits inventés écartés")
    split = s.gap(6)
    s.gap(20)
    s.msg("risk", "risk", "mode dégradé : score des règles,\njustification écrite par le code")
    bottom = s.gap(6)
    s.frame(250, top, 945, bottom, "alt", "[modèle disponible et sortie valide]",
            splits=[(split, "[sinon : quota atteint, panne ou sortie invalide]")])
    s.gap(6)
    s.msg("risk", "pg", "INSERT risk_assessments")
    s.msg("risk", "pg", "audit risk_assessed\n(acteur ai-agent)")
    s.note(20, 440, ["Score, niveau, justification et faits cités s'affichent",
                     "aux approbateurs. L'analyse ne fait jamais avancer la",
                     "demande : la décision reste humaine."])
    return s.finish()

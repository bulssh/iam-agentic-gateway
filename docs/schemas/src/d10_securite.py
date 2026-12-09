from svgkit import Diagram


def build():
    d = Diagram(960, 660)
    d.group(10, 10, 210, 370, "Non fiable", kind="untrust")
    d.group(258, 10, 444, 370, "Zone de confiance : réseau Docker interne", kind="trust")
    d.group(740, 10, 210, 370, "Externe, non fiable", kind="untrust")

    u = d.box(28, 60, 174, 74, "Utilisateur", ["navigateur, console"], kind="human")
    tx = d.box(28, 170, 174, 104, "Textes libres", ["justifications, demandes", "au copilote : traités",
                                                    "comme des données,", "jamais obéis"], kind="warn", size=11.5)
    api = d.box(278, 52, 404, 56, "API gateway", ["authentification, RBAC, X-Request-ID, audit"], kind="ui")
    sv = d.box(278, 132, 190, 62, "Services métier", ["demandes, circuit,", "réconciliation"], kind="svc", size=11.5)
    ia = d.box(492, 132, 190, 62, "Module IA", ["conseille, ne décide pas,", "n'écrit jamais"], kind="ia",
               size=11.5)
    db = d.box(278, 218, 404, 48, "PostgreSQL (source de vérité) · Qdrant · Redis", [], kind="data")
    mp = d.box(278, 296, 190, 64, "MidPoint", ["exécute les demandes", "approuvées"], kind="hub", size=11.5)
    tg = d.box(492, 296, 190, 64, "Systèmes cibles", ["LDAP, Odoo, intranet,", "Keycloak"], kind="hub", size=11.5)
    llm = d.box(758, 126, 174, 74, "Fournisseur LLM", ["Groq ou Ollama", "(format OpenAI)"], kind="ext")

    d.arrow([u.r(), (api["x"], u.cy)])
    d.badge(240, u.cy, 1)
    d.arrow([tx.r(), (sv["x"], tx.cy - 40)], dashed=True)
    d.arrow([api.b(-107), sv.t()])
    d.arrow([api.b(107), ia.t()])
    d.arrow([(ia["x"] + ia["w"], 150), (llm["x"], 150)])
    d.badge(720, 150, 2)
    d.arrow([(llm["x"], 180), (ia["x"] + ia["w"], 180)])
    d.badge(720, 180, 3)
    d.arrow([sv.b(), (sv.cx, db["y"])])
    d.arrow([ia.b(), (ia.cx, db["y"])])
    d.arrow([(sv["x"] + 24, sv["y"] + sv["h"]), (sv["x"] + 24, 206), (264, 206), (264, mp.cy), mp.l()])
    d.badge(264, 268, 4)
    d.arrow([mp.r(), tg.l()])

    boxes = [
        ("Entrée console", [["Jeton JWT de 15 minutes,", "révocation immédiate"],
                            ["Verrouillage après échecs,", "mot de passe initial à changer"],
                            ["RBAC à 6 rôles,", "aucun compte par défaut"]]),
        ("Sortie vers le modèle", [["Faits numérotés, sans nom", "ni email"],
                                   ["Données encadrées par des", "balises, jamais en consigne"],
                                   ["Quota du plan gratuit, clé", "API chiffrée (Fernet)"]]),
        ("Retour du modèle", [["JSON strict validé, sinon", "rejet et mode dégradé"],
                              ["Score jamais sous le plancher", "des règles ; faits inventés", "écartés"],
                              ["Outils en liste blanche,", "en lecture seule"]]),
        ("Écriture dans les cibles", [["Uniquement après le circuit", "d'approbation humain", "(quatre yeux)"],
                                      ["Écart réconcilié : clic humain", "audité, ignorer = commentaire"],
                                      ["Arrêt d'urgence global"],
                                      ["Audit en ajout seul,", "chaîné par SHA-256"]]),
    ]
    for i, (t, bullets) in enumerate(boxes):
        x = 10 + i * 238
        d.mid.append(f'<rect x="{x}" y="404" width="226" height="236" rx="6" fill="#FFFFFF" stroke="#5B6B82" '
                     f'stroke-width="1.3"/>')
        d.badge(x + 20, 428, i + 1)
        d.text(x + 38, 432.5, t, 13, "start", "bold")
        y = 462
        for lines in bullets:
            d.text(x + 14, y, "•", 12, "start", "bold")
            for ln in lines:
                d.text(x + 26, y, ln, 12, "start")
                y += 16
            y += 8
    d.h = 652
    return d

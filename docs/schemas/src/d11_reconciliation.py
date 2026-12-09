from svgkit import Diagram


def build():
    d = Diagram(960, 640)
    trig = d.pill(300, 12, 360, 46, "Déclenchement", ["bouton de l'écran Réconciliation, ou chaque nuit si activé"],
                  kind="ext", size=11.5)
    ref = d.box(20, 90, 280, 92, "Référence : état attendu", ["miroir des identités", "(identities, identity_entitlements)",
                                                             "tenu à jour par les demandes exécutées"],
                kind="data", size=11.5)
    src = d.box(660, 90, 280, 92, "Comptes réels", ["connecteurs en direct : LDAP, Odoo,", "intranet, Keycloak",
                                                   "ou instantané JSON (démo, 17 écarts)"], kind="hub", size=11.5)
    cmp_ = d.box(340, 90, 280, 92, "Comparaison", ["par système et par compte", "job enregistré (reconciliation_jobs)",
                                                   "écarts triés par gravité"], kind="svc", size=11.5)
    d.arrow([trig.b(), cmp_.t()])
    d.arrow([ref.r(), cmp_.l()])
    d.arrow([src.l(), cmp_.r()])

    # tableau des 7 types d'écart
    x0, y0 = 120, 226
    cols = [("Type d'écart (discrepancies)", 290), ("Gravité", 110), ("Action recommandée", 150),
            ("Actions possibles", 190)]
    rows = [("leaver_still_active", "départ encore actif", "critique", "désactiver", "désactiver, supprimer"),
            ("orphan_account", "compte sans identité", "haute", "supprimer", "supprimer, désactiver, importer"),
            ("disabled_still_active", "désactivé mais actif", "haute", "désactiver", "désactiver"),
            ("excess_entitlement", "droit en trop", "haute", "retirer", "retirer, importer"),
            ("missing_account", "compte manquant", "moyenne", "créer", "créer"),
            ("missing_entitlement", "droit manquant", "basse", "accorder", "accorder"),
            ("attribute_mismatch", "attribut différent", "basse", "mettre à jour", "mettre à jour")]
    W = sum(w for _, w in cols)
    rh = 30
    d.arrow([cmp_.b(), (cmp_.cx, y0)])
    d.mid.append(f'<rect x="{x0}" y="{y0}" width="{W}" height="{rh * (len(rows) + 1)}" rx="4" fill="#FFFFFF" '
                 f'stroke="#5B6B82" stroke-width="1.3"/>')
    d.mid.append(f'<rect x="{x0}" y="{y0}" width="{W}" height="{rh}" rx="4" fill="#E3E7ED" stroke="#5B6B82" '
                 f'stroke-width="1.3"/>')
    x = x0
    for name, w in cols:
        d.text(x + 10, y0 + 20, name, 12, "start", "bold")
        x += w
    sev_color = {"critique": "#A33A3A", "haute": "#B45309", "moyenne": "#8A6D1F", "basse": "#2F7D4F"}
    for i, (code, fr, sev, rec, allowed) in enumerate(rows):
        y = y0 + rh * (i + 1)
        if i:
            d.mid.append(f'<line x1="{x0}" y1="{y}" x2="{x0 + W}" y2="{y}" stroke="#D5DBE3" stroke-width="1"/>')
        d.text(x0 + 10, y + 19.5, code, 11.5, "start", "bold")
        d.text(x0 + 10 + 150, y + 19.5, fr, 11.5, "start", color="#4B5563")
        d.text(x0 + 300, y + 19.5, sev, 11.5, "start", "bold", color=sev_color[sev])
        d.text(x0 + 410, y + 19.5, rec, 11.5, "start")
        d.text(x0 + 560, y + 19.5, allowed, 11.5, "start")
    yb = y0 + rh * (len(rows) + 1)

    res = d.box(20, yb + 40, 430, 110, "Résolution humaine (écran Réconciliation)", [
        "une action parmi celles autorisées pour le type,",
        "ou « ignorer » avec un commentaire obligatoire ;",
        "action appliquée par le connecteur de la cible,",
        "tracée dans l'audit ; refusée si arrêt d'urgence"], kind="human", size=11.5)
    mon = d.box(510, yb + 40, 430, 110, "Suite donnée", [
        "écart résolu, ignoré ou en échec (statut conservé)",
        "écarts encore ouverts repris chaque nuit par la",
        "surveillance et classés par l'IA (constats)"], kind="ia", size=11.5)
    d.arrow([(x0 + 150, yb), (x0 + 150, res["y"])])
    d.arrow([res.r(), mon.l()])
    d.h = int(res["y"] + res["h"] + 14)
    return d

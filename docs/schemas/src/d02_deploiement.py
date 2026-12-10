from svgkit import Diagram


def c(d, x, y, name, image, port, kind="svc", w=180):
    return d.box(x, y, w, 62, name, [image, port], kind=kind, size=11.5, tsize=13)


def build():
    d = Diagram(960, 610)
    nav = d.pill(30, 14, 230, 50, "Navigateur", ["poste de l'utilisateur"], kind="ext", size=11.5)
    llm = d.pill(690, 14, 250, 50, "API LLM externe", ["Groq (HTTPS) ou Ollama local"], kind="ext", size=11.5)

    d.group(10, 86, 940, 510, "Hôte Docker : réseau iam-network", kind="zone", label_pos="tr")
    d.group(24, 114, 620, 470, "Profil léger : ./start.sh", kind="band")
    d.group(658, 114, 280, 470, "Ajouts du profil complet : --full", kind="zone")

    fe = c(d, 40, 150, "gateway-frontend", "nginx + React", "port 3000", kind="ui")
    gw = c(d, 290, 150, "gateway", "FastAPI + embeddings", "port 8000", kind="ui")
    gdb = d.cyl(40, 250, 150, 74, "gateway-db", ["postgres:15 · 5434"], size=11.5, tsize=12.5)
    rd = d.cyl(206, 250, 134, 74, "redis", ["redis:7 · 6379"], size=11.5, tsize=12.5)
    qd = d.cyl(420, 250, 200, 74, "qdrant", ["v1.12.4 · 6333 / 6334"], size=11.5, tsize=12.5)
    mp = c(d, 290, 364, "midpoint", "evolveum/midpoint:4.4", "port 8080", kind="hub")
    mdb = d.cyl(60, 358, 170, 74, "midpoint-postgres", ["postgres:15 · 5433"], size=11.5, tsize=12.5)
    idb = d.cyl(140, 484, 170, 74, "intranet-db", ["postgres:15 · 55432"], size=11.5, tsize=12.5)
    ld = c(d, 400, 490, "openldap", "osixia/openldap:1.5.0", "ports 10389 / 10636", kind="hub", w=200)

    od = c(d, 678, 150, "odoo", "odoo:17", "port 8069", kind="hub", w=240)
    odb = d.cyl(708, 224, 180, 62, "odoo-db", ["postgres:15"], size=11.5, tsize=12.5)
    kc = c(d, 678, 312, "keycloak", "keycloak:23.0", "port 8081", kind="hub", w=240)
    kdb = d.cyl(708, 386, 180, 62, "keycloak-db", ["postgres:15"], size=11.5, tsize=12.5)
    pla = c(d, 678, 490, "phpldapadmin", "osixia/phpldapadmin", "port 8088", kind="svc", w=240)

    d.arrow([nav.b(), (nav.cx, fe["y"])], "HTTP :3000", at=(nav.cx, 104))
    d.arrow([fe.r(), gw.l()], "/api")
    d.arrow([(gw.cx + 40, gw["y"]), (gw.cx + 40, 39), (llm["x"], 39)], "sortant, si configuré", dashed=True,
            at=(560, 39))
    # bus vers les bases de la gateway
    d.arrow([gw.b(), (gw.cx, 232), (gdb.cx, 232), (gdb.cx, gdb["y"])])
    d.arrow([(gw.cx, 232), (rd.cx, 232), (rd.cx, rd["y"])])
    d.arrow([(gw.cx, 232), (qd.cx, 232), (qd.cx, qd["y"])])
    d.arrow([(gw.cx, 232), (gw.cx + 0.01, mp["y"])], "REST", at=(gw.cx, 340))
    d.arrow([mp.l(), (mdb["x"] + mdb["w"], mp.cy)], head=False)
    d.arrow([mp.b(), (mp.cx, 470), (ld.cx, 470), (ld.cx, ld["y"])], "connecteur LDAP", at=(470, 470))
    # la gateway alimente elle-même l'intranet, Odoo et Keycloak
    d.arrow([(gdb.cx, 232), (32, 232), (32, idb.cy), (idb["x"], idb.cy)], "SQL", at=(32, 470))
    d.arrow([gw.r(), (od["x"], od.cy)], "XML-RPC", at=(560, gw.cy), dashed=True)
    d.arrow([(648, gw.cy), (648, kc.cy), (kc["x"], kc.cy)], "API d'admin", at=(648, 290), dashed=True)
    d.arrow([od.b(), (od.cx, odb["y"])], head=False)
    d.arrow([kc.b(), (kc.cx, kdb["y"])], head=False)
    d.arrow([pla.l(), ld.r()], dashed=True)
    return d

from svgkit import Diagram, KINDS

HEAD = {
    "id": ("#DCE7F5", "#3B6EA8"),
    "wf": ("#E3E7ED", "#5B6B82"),
    "ia": ("#E7DFF3", "#6B4FA0"),
    "rc": ("#DDEFE4", "#2F7D4F"),
    "au": ("#F6E9CF", "#A87A22"),
}
ROW = 15.5
W = 170


class T:
    def __init__(self, d, x, y, name, rows, dom):
        self.x, self.y, self.name = x, y, name
        self.rows = rows
        fill, stroke = HEAD[dom]
        h = 24 + len(rows) * ROW + 6
        self.h = h
        d.mid.append(f'<rect x="{x}" y="{y}" width="{W}" height="{h}" rx="4" fill="#FFFFFF" stroke="{stroke}" '
                     f'stroke-width="1.3"/>')
        d.mid.append(f'<path d="M{x},{y + 4} a4,4 0 0 1 4,-4 h{W - 8} a4,4 0 0 1 4,4 v20 h-{W} Z" fill="{fill}" '
                     f'stroke="{stroke}" stroke-width="1.3"/>')
        d.text(x + W / 2, y + 16.5, name, 12, "middle", "bold")
        for i, r in enumerate(rows):
            ry = y + 24 + (i + 1) * ROW - 2
            key = ""
            if r.endswith(" PK"):
                r, key = r[:-3], "PK"
            elif r.endswith(" FK"):
                r, key = r[:-3], "FK"
            elif " FK>" in r:
                r, tgt = r.split(" FK>")
                key = "FK → " + tgt
            d.text(x + 8, ry, r, 11, "start", "bold" if key == "PK" else "normal",
                   color="#3B6EA8" if key.startswith("FK") else "#1F2937")
            if key:
                d.text(x + W - 8, ry, key, 9.5, "end", "bold", color="#6B7280")
        self.d = d

    def ry(self, i):
        return self.y + 24 + i * ROW + ROW / 2 + 1

    @property
    def bottom(self):
        return self.y + self.h

    @property
    def r(self):
        return self.x + W


def build():
    d = Diagram(982, 900)
    xs = [14, 210, 406, 602, 798]
    titles = ["Miroir des identités", "Demandes et approbations", "Intelligence artificielle",
              "Réconciliation · fournisseurs LLM", "Audit · règles · sécurité"]
    doms = ["id", "wf", "ia", "rc", "au"]
    for x, t, dm in zip(xs, titles, doms):
        d.text(x + W / 2, 18, t, 12, "middle", "bold", color=HEAD[dm][1])
    G = 26

    def col(x, specs, y=30):
        out = []
        for name, rows, dm in specs:
            t = T(d, x, y, name, rows, dm)
            out.append(t)
            y = t.bottom + G
        return out

    idt, ent, br, sod = col(xs[0], [
        ("identities", ["id PK", "employee_id", "username", "department", "job_title", "manager_id FK", "status",
                        "hire_date · end_date", "last_login_at", "attributes (JSONB)"], "id"),
        ("identity_entitlements", ["id PK", "identity_id FK", "target_system", "entitlement", "source",
                                   "business_role_id FK", "expires_at"], "id"),
        ("business_roles", ["id PK", "name", "sensitivity", "entitlements (JSONB)", "midpoint_role_oid"], "id"),
        ("sod_rules", ["id PK", "name", "entitlement_a", "entitlement_b", "severity", "explanation"], "id"),
    ])
    op, wi, ad, wc = col(xs[1], [
        ("provisioning_operations", ["id PK", "request_type", "status", "account_id", "input_attributes (JSONB)",
                                     "requested_by", "request_id", "execution_result (JSONB)"], "wf"),
        ("workflow_instances", ["id PK", "operation_id FK", "workflow_config_id FK", "status", "current_level",
                                "levels (JSONB)", "expires_at"], "wf"),
        ("approval_decisions", ["id PK", "workflow_instance_id FK", "level", "approver_id", "decision",
                                "comments"], "wf"),
        ("workflow_configs", ["id PK", "request_type", "approval_levels (JSONB)", "is_active"], "wf"),
    ])
    ra, ar, ap, fd = col(xs[2], [
        ("risk_assessments", ["id PK", "operation_id FK", "score · level", "facts (JSONB)", "justification",
                              "recommendation", "degraded"], "ia"),
        ("agent_runs", ["id PK", "kind", "goal", "on_behalf_of", "steps (JSONB)", "conclusion (JSONB)",
                        "status"], "ia"),
        ("action_plans", ["id PK", "agent_run_id FK", "actions (JSONB)", "status", "decided_by"], "ia"),
        ("findings", ["id PK", "run_id FK", "identity_id FK>identities", "operation_id FK", "kind · severity",
                      "priority · rule_priority", "fingerprint", "status"], "ia"),
    ])
    rj, dc, lp, lc = col(xs[3], [
        ("reconciliation_jobs", ["id PK", "source", "status", "target_systems (JSONB)", "stats (JSONB)"], "rc"),
        ("discrepancies", ["id PK", "job_id FK", "identity_id FK>identities", "discrepancy_type", "severity",
                           "expected · actual (JSONB)", "status · resolution"], "rc"),
        ("llm_providers", ["id PK", "base_url · model", "api_key_encrypted", "structured_output",
                           "is_active"], "ia"),
        ("llm_calls", ["id PK", "purpose", "provider · model", "status", "prompt/completion_tokens"], "ia"),
    ])
    al, gu, rt, ss, atr, arv = col(xs[4], [
        ("audit_logs", ["id PK", "seq", "actor · actor_type", "on_behalf_of", "action · status", "request_id",
                        "details (JSONB)", "prev_hash", "entry_hash"], "au"),
        ("gateway_users", ["id PK", "username", "roles (JSONB)", "password_hash", "tokens_valid_after"], "au"),
        ("revoked_tokens", ["jti PK", "expires_at"], "au"),
        ("system_states", ["id PK", "key", "value (JSONB)"], "au"),
        ("attribute_rules", ["id PK", "target_system", "target_attribute", "expression", "version"], "au"),
        ("attribute_rule_versions", ["id PK", "rule_id FK", "version", "expression", "changed_by"], "au"),
    ])

    C = "#5B6B82"
    a = lambda pts, **k: d.arrow(pts, width=1.2, color=C, **k)

    def down(upper, lower, dx=0, up=True):
        x = upper.x + W / 2 + dx
        if up:
            a([(x, lower.y), (x, upper.bottom)])
        else:
            a([(x, upper.bottom), (x, lower.y)])

    # identities.manager_id -> identities (boucle à droite)
    a([(idt.r, idt.ry(5)), (idt.r + 8, idt.ry(5)), (idt.r + 8, idt.ry(0)), (idt.r, idt.ry(0))])
    down(idt, ent)                       # identity_entitlements.identity_id
    down(ent, br, up=False)              # identity_entitlements.business_role_id
    down(op, wi)                         # workflow_instances.operation_id
    down(wi, ad)                         # approval_decisions.workflow_instance_id
    down(ar, ap)                         # action_plans.agent_run_id
    down(rj, dc)                         # discrepancies.job_id
    down(atr, arv)                       # attribute_rule_versions.rule_id
    # workflow_instances.workflow_config_id -> workflow_configs (gouttière droite)
    a([(wi.r, wi.ry(2)), (wi.r + 7, wi.ry(2)), (wi.r + 7, wc.ry(0)), (wc.r, wc.ry(0))])
    # risk_assessments.operation_id et findings.operation_id -> provisioning_operations
    lane = op.r + 16
    a([(ra.x, ra.ry(1)), (lane, ra.ry(1)), (lane, op.ry(0)), (op.r, op.ry(0))])
    a([(fd.x, fd.ry(3)), (lane, fd.ry(3)), (lane, ra.ry(1))], head=False)
    # findings.run_id -> agent_runs (gouttière droite)
    a([(fd.r, fd.ry(1)), (fd.r + 8, fd.ry(1)), (fd.r + 8, ar.ry(0)), (ar.r, ar.ry(0))])
    low = max(t.bottom for t in (sod, wc, fd, lc, arv))

    y = low + 22
    d.text(14, y, "Flèche : clé étrangère vers la table référencée ; « FK → table » : référence vers une autre colonne. "
                  "JSONB : données semi-structurées.", 11, "start", color="#4B5563", italic=True)
    d.text(14, y + 16, "Non représentées : connector_configurations, target_account_states, rollback_actions, "
                       "vector_log_entries (tables techniques).", 11, "start", color="#4B5563", italic=True)
    d.text(14, y + 32, "audit_logs est en ajout seul : triggers qui refusent UPDATE, DELETE et TRUNCATE ; "
                       "chaque entrée est chaînée par SHA-256 (prev_hash, entry_hash).", 11, "start",
           color="#4B5563", italic=True)
    d.h = int(y + 44)
    return d

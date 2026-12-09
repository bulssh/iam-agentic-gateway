"""
Regles d'attributs (RGL-01 a RGL-03).

Une regle calcule un attribut cible a partir des donnees RH, par une expression
Jinja2 executee en bac a sable :
  - environnement SandboxedEnvironment de Jinja2 (pas d'acces aux attributs
    internes Python, pas d'import, boucles bornees) ;
  - expression de 500 caracteres au plus, resultat de 255 caracteres au plus ;
  - seules quelques fonctions de mise en forme sont exposees.

Les regles sont stockees en base (attribute_rules) et versionnees
(attribute_rule_versions) : chaque modification garde la version precedente,
qui peut etre restauree. Ordre d'evaluation : attributs communs (cible
« identity » : login, email, nom affiche), puis chaque systeme cible, par
priorite decroissante ; un attribut calcule est disponible pour les regles
suivantes.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional

import structlog
from jinja2 import StrictUndefined
from jinja2.exceptions import SecurityError, TemplateError
from jinja2.sandbox import SandboxedEnvironment
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger()

IDENTITY = "identity"
TARGETS = (IDENTITY, "ldap", "odoo", "keycloak", "intranet")
MAX_EXPRESSION = 500
MAX_RESULT = 255
ATTRIBUTE_PATTERN = r"^[a-z][a-z0-9_]{0,59}$"


class RuleError(Exception):
    """Regle invalide ou en echec ; le message est montre a l'administrateur."""


def normalize_name(value: Any) -> str:
    """Sans accents, minuscules, lettres et chiffres ; les separateurs deviennent des tirets."""
    value = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _env() -> SandboxedEnvironment:
    env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
    env.filters.update({"normalize_name": normalize_name,
                        "initial": lambda v: normalize_name(v)[:1]})
    env.globals = {"range": env.globals.get("range")}
    return env


_ENV = _env()


def render(expression: str, context: Dict[str, Any]) -> str:
    if len(expression) > MAX_EXPRESSION:
        raise RuleError(f"Expression trop longue ({len(expression)} > {MAX_EXPRESSION} caracteres)")
    try:
        result = _ENV.from_string(expression).render(**context).strip()
    except SecurityError as exc:
        raise RuleError(f"Operation interdite dans une regle : {exc}") from exc
    except TemplateError as exc:
        raise RuleError(f"Regle invalide : {exc}") from exc
    except Exception as exc:  # erreur d'execution (division par zero, type...)
        raise RuleError(f"Echec de la regle : {type(exc).__name__}: {exc}") from exc
    if len(result) > MAX_RESULT:
        raise RuleError(f"Resultat trop long ({len(result)} > {MAX_RESULT} caracteres)")
    return result


def validate(expression: str) -> None:
    """Verifie qu'une expression se compile (la securite est assuree a l'execution)."""
    if len(expression) > MAX_EXPRESSION:
        raise RuleError(f"Expression trop longue ({len(expression)} > {MAX_EXPRESSION} caracteres)")
    try:
        _ENV.parse(expression)
    except TemplateError as exc:
        raise RuleError(f"Syntaxe invalide : {exc}") from exc


def _row(r) -> Dict[str, Any]:
    return {"id": str(r.id), "target_system": r.target_system, "target_attribute": r.target_attribute,
            "expression": r.expression, "priority": r.priority, "is_active": r.is_active,
            "description": r.description, "version": r.version, "updated_by": r.updated_by,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None}


class RuleEngine:
    def __init__(self, session: AsyncSession):
        self.session = session

    # --- Lecture ------------------------------------------------------------

    async def list(self, target_system: Optional[str] = None, active_only: bool = False) -> List[Dict[str, Any]]:
        rows = (await self.session.execute(text("""
            SELECT * FROM attribute_rules
            WHERE (CAST(:t AS text) IS NULL OR target_system = :t) AND (NOT :a OR is_active)
            ORDER BY CASE WHEN target_system = 'identity' THEN 0 ELSE 1 END, target_system, priority DESC
        """), {"t": target_system, "a": active_only})).all()
        return [_row(r) for r in rows]

    async def get(self, rule_id: str) -> Optional[Dict[str, Any]]:
        row = (await self.session.execute(text("SELECT * FROM attribute_rules WHERE id = CAST(:id AS uuid)"),
                                          {"id": rule_id})).first()
        return _row(row) if row else None

    async def versions(self, rule_id: str) -> List[Dict[str, Any]]:
        rows = (await self.session.execute(text("""
            SELECT version, expression, priority, is_active, description, changed_by, changed_at
            FROM attribute_rule_versions WHERE rule_id = CAST(:id AS uuid) ORDER BY version DESC
        """), {"id": rule_id})).all()
        return [{**dict(r._mapping), "changed_at": r.changed_at.isoformat()} for r in rows]

    # --- Calcul -------------------------------------------------------------

    async def compute(self, data: Dict[str, Any], targets: Optional[List[str]] = None,
                      rules: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """Attributs calcules par cible, et erreurs eventuelles (une regle en echec n'arrete pas les autres)."""
        rules = rules if rules is not None else await self.list(active_only=True)
        context = {k: v for k, v in data.items() if v is not None}
        for key in ("first_name", "last_name", "department", "job_title", "manager"):
            context.setdefault(key, "")
        result: Dict[str, Dict[str, str]] = {}
        errors: List[Dict[str, str]] = []
        wanted = [IDENTITY] + [t for t in (targets or TARGETS) if t != IDENTITY]
        for target in wanted:
            values: Dict[str, str] = {}
            scope = dict(context) if target == IDENTITY else {**context, **result.get(IDENTITY, {})}
            for rule in sorted((r for r in rules if r["target_system"] == target and r["is_active"]),
                               key=lambda r: -r["priority"]):
                if target == IDENTITY and context.get(rule["target_attribute"]):
                    # Valeur deja fournie (saisie explicite ou identifiant rendu unique) : elle prime.
                    values[rule["target_attribute"]] = str(context[rule["target_attribute"]])
                    scope[rule["target_attribute"]] = values[rule["target_attribute"]]
                    continue
                try:
                    values[rule["target_attribute"]] = render(rule["expression"], scope)
                    scope[rule["target_attribute"]] = values[rule["target_attribute"]]
                except RuleError as exc:
                    errors.append({"target_system": target, "attribute": rule["target_attribute"], "error": str(exc)})
            if target == IDENTITY:
                context.update(values)
            result[target] = values
        return {"attributes": result, "errors": errors}

    async def identity_attributes(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Login (rendu unique), email et nom affiche d'une arrivee, selon les regles actives."""
        computed = await self.compute(data, targets=[IDENTITY])
        attrs = dict(computed["attributes"][IDENTITY])
        login = attrs.get("login")
        if login:
            base, n = login[:60], 1
            taken = {r[0] for r in (await self.session.execute(text(
                "SELECT username FROM identities WHERE username LIKE :p"), {"p": f"{base}%"})).all()}
            while login in taken:
                n += 1
                login = f"{base}{n}"
            if login != attrs["login"]:
                ctx = {**data, "login": login}
                rules = [r for r in await self.list(IDENTITY, active_only=True) if r["target_attribute"] != "login"]
                again = await self.compute(ctx, targets=[IDENTITY], rules=rules)
                attrs.update(again["attributes"][IDENTITY])
                attrs["login"] = login
        return {"attributes": attrs, "errors": computed["errors"]}

    # --- Ecriture (versionnee) ---------------------------------------------

    async def _version(self, rule: Dict[str, Any], user: str) -> None:
        await self.session.execute(text("""
            INSERT INTO attribute_rule_versions (rule_id, version, expression, priority, is_active, description,
                                                 changed_by)
            VALUES (CAST(:id AS uuid), :v, :e, :p, :a, :d, :u)
        """), {"id": rule["id"], "v": rule["version"], "e": rule["expression"], "p": rule["priority"],
               "a": rule["is_active"], "d": rule["description"], "u": user})

    async def create(self, data: Dict[str, Any], user: str) -> Dict[str, Any]:
        validate(data["expression"])
        exists = (await self.session.execute(text(
            "SELECT 1 FROM attribute_rules WHERE target_system = :t AND target_attribute = :a"),
            {"t": data["target_system"], "a": data["target_attribute"]})).first()
        if exists:
            raise RuleError("Une regle existe deja pour cet attribut : modifiez-la")
        row = (await self.session.execute(text("""
            INSERT INTO attribute_rules (target_system, target_attribute, expression, priority, is_active,
                                         description, updated_by)
            VALUES (:t, :a, :e, :p, :act, :d, :u) RETURNING *
        """), {"t": data["target_system"], "a": data["target_attribute"], "e": data["expression"],
               "p": data.get("priority", 50), "act": data.get("is_active", True), "d": data.get("description"),
               "u": user})).first()
        rule = _row(row)
        await self._version(rule, user)
        await self.session.commit()
        return rule

    async def update(self, rule_id: str, changes: Dict[str, Any], user: str) -> Dict[str, Any]:
        current = await self.get(rule_id)
        if current is None:
            raise RuleError("Regle introuvable")
        merged = {**current, **{k: v for k, v in changes.items() if v is not None}}
        validate(merged["expression"])
        if all(merged[k] == current[k] for k in ("expression", "priority", "is_active", "description")):
            return current
        row = (await self.session.execute(text("""
            UPDATE attribute_rules SET expression = :e, priority = :p, is_active = :a, description = :d,
                   version = version + 1, updated_by = :u, updated_at = now()
            WHERE id = CAST(:id AS uuid) RETURNING *
        """), {"id": rule_id, "e": merged["expression"], "p": merged["priority"], "a": merged["is_active"],
               "d": merged["description"], "u": user})).first()
        rule = _row(row)
        await self._version(rule, user)
        await self.session.commit()
        return rule

    async def restore(self, rule_id: str, version: int, user: str) -> Dict[str, Any]:
        old = (await self.session.execute(text("""
            SELECT expression, priority, is_active, description FROM attribute_rule_versions
            WHERE rule_id = CAST(:id AS uuid) AND version = :v
        """), {"id": rule_id, "v": version})).first()
        if old is None:
            raise RuleError(f"Version {version} introuvable")
        return await self.update(rule_id, dict(old._mapping), user)

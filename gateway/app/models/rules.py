"""Schemas des regles d'attributs (RGL-01 a RGL-03)."""
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

TargetSystem = Literal["identity", "ldap", "odoo", "keycloak", "intranet"]


class RuleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_system: TargetSystem
    target_attribute: str = Field(pattern=r"^[a-z][a-z0-9_]{0,59}$")
    expression: str = Field(min_length=1, max_length=500)
    priority: int = Field(default=50, ge=0, le=1000)
    is_active: bool = True
    description: Optional[str] = Field(default=None, max_length=500)


class RuleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expression: Optional[str] = Field(default=None, min_length=1, max_length=500)
    priority: Optional[int] = Field(default=None, ge=0, le=1000)
    is_active: Optional[bool] = None
    description: Optional[str] = Field(default=None, max_length=500)


class RuleTest(BaseModel):
    """Essai d'une expression (ou de toutes les regles actives) sur des donnees d'exemple."""
    model_config = ConfigDict(extra="forbid")
    expression: Optional[str] = Field(default=None, max_length=500)
    data: Dict[str, Any] = Field(default_factory=dict)
    targets: Optional[List[TargetSystem]] = None

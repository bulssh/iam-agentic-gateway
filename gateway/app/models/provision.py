"""
Modeles Pydantic / SQLModel pour les operations de provisionnement.

Definit :
  - TargetSystem (enum) : LDAP, SQL, ODOO, MIDPOINT
  - OperationType : CREATE, UPDATE, DELETE, ENABLE, DISABLE
  - OperationStatus : PENDING, AWAITING_APPROVAL, IN_PROGRESS, SUCCESS, FAILED
  - ProvisioningRequest / ProvisioningResponse : schemas API
  - ProvisioningOperation : enregistrement DB d'une operation
  - RollbackAction, TargetAccountState : suivi des rollbacks
"""
from sqlmodel import SQLModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum
import uuid


class OperationType(str, Enum):
    """Type d'operation de provisionnement."""
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    DISABLE = "disable"
    ENABLE = "enable"


class OperationStatus(str, Enum):
    """Statut d'une operation."""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUCCESS = "success"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class TargetSystem(str, Enum):
    """Systemes cibles disponibles."""
    LDAP = "LDAP"
    AD = "AD"
    SQL = "SQL"
    ODOO = "ODOO"
    GLPI = "GLPI"
    KEYCLOAK = "KEYCLOAK"
    FIREBASE = "FIREBASE"


# Request/Response Schemas
class ProvisioningRequest(SQLModel):
    """Requete de provisionnement depuis MidPoint."""
    operation: OperationType
    target_systems: List[TargetSystem]
    account_id: str
    attributes: Dict[str, Any]
    policy_id: Optional[str] = None
    correlation_id: Optional[str] = None
    require_approval: Optional[bool] = False


class ProvisioningResponse(SQLModel):
    """Reponse de provisionnement vers MidPoint."""
    status: OperationStatus
    operation_id: str
    calculated_attributes: Dict[str, Dict[str, Any]]
    message: str
    timestamp: datetime
    errors: Optional[List[Dict[str, str]]] = None


# Database Models
class ProvisioningOperation(SQLModel, table=True):
    """Operation de provisionnement en base."""
    __tablename__ = "provisioning_operations"

    id: Optional[str] = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    correlation_id: Optional[str] = Field(default=None, index=True)
    operation_type: OperationType
    account_id: str = Field(index=True)
    status: OperationStatus = Field(default=OperationStatus.PENDING)
    target_systems: str  # JSON string of target systems
    input_attributes: str  # JSON string
    calculated_attributes: Optional[str] = None  # JSON string
    policy_id: Optional[str] = None
    error_message: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
    created_by: Optional[str] = None



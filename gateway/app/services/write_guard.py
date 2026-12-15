"""Point de contrôle avant les effets externes. Aucun cache du drapeau d'arrêt."""
from app.services.audit_service import AuditService


async def writes_enabled(session) -> bool:
    return await AuditService(session).get_system_state("provisioning_enabled", "true") == "true"


async def require_writes() -> None:
    from app.core.database import async_session
    from app.services.workflow_engine import WorkflowError

    async with async_session() as session:
        if not await writes_enabled(session):
            raise WorkflowError("Provisionnement suspendu", 503)

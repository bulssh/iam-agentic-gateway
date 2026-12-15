"""Dépendance pour les mutations directes."""
from fastapi import Depends, HTTPException

from app.core.database import get_session
from app.services.write_guard import writes_enabled


async def check_provisioning(session=Depends(get_session)) -> None:
    if not await writes_enabled(session):
        raise HTTPException(503, "Provisionnement suspendu")

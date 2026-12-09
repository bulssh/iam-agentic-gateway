"""Embeddings locaux (IA niveau 0) : FastEmbed, modele multilingue, execute dans la gateway.

Aucun texte ne quitte la machine pour etre vectorise. Le modele est charge a la
premiere utilisation (telecharge une fois dans EMBEDDING_CACHE_DIR) ; s'il est
indisponible, la recherche par similarite est simplement desactivee.
"""
from __future__ import annotations

import asyncio
from typing import List, Optional, Protocol

import structlog

from app.core.config import settings

logger = structlog.get_logger()


class Embedder(Protocol):
    dim: int
    name: str

    async def embed(self, texts: List[str]) -> List[List[float]]: ...


class FastEmbedder:
    """Modele FastEmbed (ONNX, CPU). Charge paresseusement, une seule fois."""

    def __init__(self, model_name: Optional[str] = None, cache_dir: Optional[str] = None):
        from fastembed import TextEmbedding

        self.name = model_name or settings.EMBEDDING_MODEL
        self._cache_dir = cache_dir or settings.EMBEDDING_CACHE_DIR
        info = next((m for m in TextEmbedding.list_supported_models() if m["model"] == self.name), None)
        if info is None:
            raise ValueError(f"Modele d'embedding non pris en charge par FastEmbed : {self.name}")
        self.dim = int(info["dim"])
        self._model = None
        self._lock = asyncio.Lock()

    async def _load(self):
        async with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding

                self._model = await asyncio.to_thread(TextEmbedding, self.name, cache_dir=self._cache_dir)
                logger.info("Modele d'embedding charge", model=self.name, dim=self.dim)
        return self._model

    async def embed(self, texts: List[str]) -> List[List[float]]:
        model = await self._load()
        vectors = await asyncio.to_thread(lambda: list(model.embed(texts)))
        return [v.tolist() for v in vectors]


_embedder: Optional[Embedder] = None
_failed = False


def get_embedder() -> Optional[Embedder]:
    """Embedder partage ; None si FastEmbed n'est pas utilisable (recherche par similarite desactivee)."""
    global _embedder, _failed
    if _embedder is None and not _failed:
        try:
            _embedder = FastEmbedder()
        except Exception as exc:
            _failed = True
            logger.warning("Embeddings indisponibles", error=str(exc))
    return _embedder


def set_embedder(embedder: Optional[Embedder]) -> None:
    """Remplace l'embedder (tests)."""
    global _embedder, _failed
    _embedder, _failed = embedder, False

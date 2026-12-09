"""Chiffrement des secrets stockes en base (SEC-05), cle Fernet APP_ENCRYPTION_KEY."""
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


class EncryptionUnavailable(RuntimeError):
    pass


def _fernet() -> Fernet:
    key = settings.APP_ENCRYPTION_KEY
    if not key:
        raise EncryptionUnavailable("APP_ENCRYPTION_KEY absente : impossible de stocker un secret (./start.sh la genere)")
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError) as exc:
        raise EncryptionUnavailable("APP_ENCRYPTION_KEY invalide (cle Fernet attendue)") from exc


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise EncryptionUnavailable("Secret illisible : APP_ENCRYPTION_KEY a change ?") from exc


# Secrets places dans une configuration JSON (mots de passe des connecteurs) :
# la valeur chiffree porte un prefixe pour etre reconnue a la lecture.
SEALED_PREFIX = "enc:v1:"


def is_sealed(value) -> bool:
    return isinstance(value, str) and value.startswith(SEALED_PREFIX)


def seal(value: str) -> str:
    return value if is_sealed(value) else SEALED_PREFIX + encrypt(value)


def unseal(value):
    return decrypt(value[len(SEALED_PREFIX):]) if is_sealed(value) else value


def unseal_config(config: dict) -> dict:
    """Configuration en clair pour l'usage interne (jamais renvoyee par l'API)."""
    return {k: unseal(v) for k, v in (config or {}).items()}

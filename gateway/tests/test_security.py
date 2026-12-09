"""Tests du module de securite : hachage des mots de passe et jetons JWT."""
import pytest
from fastapi import HTTPException

from app.core.security import create_access_token, decode_token, get_password_hash, verify_password


def test_hachage_mot_de_passe():
    hashed = get_password_hash("un-mot-de-passe")
    assert hashed != "un-mot-de-passe"
    assert verify_password("un-mot-de-passe", hashed)
    assert not verify_password("autre", hashed)


def test_jeton_aller_retour():
    token = create_access_token({"sub": "alice", "role": "viewer"})
    payload = decode_token(token)
    assert payload["sub"] == "alice"
    assert "exp" in payload


def test_jeton_altere_refuse():
    token = create_access_token({"sub": "alice"})
    with pytest.raises(HTTPException):
        decode_token(token[:-2] + ("aa" if not token.endswith("aa") else "bb"))

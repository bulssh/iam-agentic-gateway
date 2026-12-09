"""Configuration commune des tests.

Les secrets sont fixes avant tout import de l'application : sans eux la
gateway refuse de demarrer (validate_secrets).
"""
import os

if len(os.environ.get("JWT_SECRET_KEY", "")) < 32:
    os.environ["JWT_SECRET_KEY"] = "secret-de-test-uniquement-0123456789abcdef"
if os.environ.get("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

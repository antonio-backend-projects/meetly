# auth.py
import os
import secrets
from dotenv import load_dotenv
from fastapi import HTTPException, status, Depends, Request
from fastapi.security import (
    HTTPBearer, HTTPAuthorizationCredentials,
    HTTPBasic, HTTPBasicCredentials
)

load_dotenv()

# Schemi SEPARATI per evitare conflitti
bearer_scheme = HTTPBearer(auto_error=False)
basic_scheme = HTTPBasic()

ADMIN_USER = os.getenv("ADMIN_USER", "")
ADMIN_PASS = os.getenv("ADMIN_PASS", "")

def verify_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)
):
    """
    Verifica bearer token per le API pubbliche.
    Se PUBLIC_FRONTEND=true, salta la verifica.
    """
    allow_public = os.getenv("PUBLIC_FRONTEND", "false").lower() == "true"
    correct_token = os.getenv("CHATBOT_API_TOKEN")

    if allow_public:
        return True

    if not correct_token:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Token non configurato nel server"
        )
    if not credentials or credentials.credentials != correct_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token non valido",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return True

def admin_required(credentials: HTTPBasicCredentials = Depends(basic_scheme)) -> str:
    """
    HTTP Basic per l'area Admin (/admin/kb).
    """
    correct_user = secrets.compare_digest(credentials.username, ADMIN_USER)
    correct_pass = secrets.compare_digest(credentials.password, ADMIN_PASS)
    if not (ADMIN_USER and ADMIN_PASS and correct_user and correct_pass):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenziali amministratore non valide.",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username

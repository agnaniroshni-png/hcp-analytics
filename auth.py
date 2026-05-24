"""
auth.py
Handles JWT creation and verification.
For now we use a simple shared secret (HS256).
In production this would verify tokens issued by Okta / Azure AD.
"""

from datetime import datetime, timedelta
from jose import JWTError, jwt
from fastapi import HTTPException, Security
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

# ── Secret key ────────────────────────────────────────────────────────────
# In production: load from environment variable / secrets manager
SECRET_KEY  = "hcp-analytics-dev-secret-change-in-production"
ALGORITHM   = "HS256"
TOKEN_EXPIRY_HOURS = 8

# ── HTTP Bearer extractor ─────────────────────────────────────────────────
bearer_scheme = HTTPBearer()

# ── Demo users (simulates what Okta would provide) ────────────────────────
DEMO_USERS = {
    "rep.ne01@pharma.com":        {"password": "demo123", "role": "rep",     "territory": "NE-01"},
    "rep.ne02@pharma.com":        {"password": "demo123", "role": "rep",     "territory": "NE-02"},
    "rep.se01@pharma.com":        {"password": "demo123", "role": "rep",     "territory": "SE-01"},
    "rep.mw01@pharma.com":        {"password": "demo123", "role": "rep",     "territory": "MW-01"},
    "rep.wc01@pharma.com":        {"password": "demo123", "role": "rep",     "territory": "WC-01"},
    "mgr.ne@pharma.com":          {"password": "demo123", "role": "manager", "territory": "NE-01"},
    "brand.mgr@pharma.com":       {"password": "demo123", "role": "admin",   "territory": None},
    "medical.affairs@pharma.com": {"password": "demo123", "role": "admin",   "territory": None},
}


def create_token(user_id: str) -> str:
    """
    Create a signed JWT for a given user.
    Payload contains: user_id, role, territory, expiry.
    """
    user = DEMO_USERS.get(user_id)
    if not user:
        raise HTTPException(status_code=401, detail="Unknown user")

    payload = {
        "sub":       user_id,
        "role":      user["role"],
        "territory": user["territory"],
        "exp":       datetime.utcnow() + timedelta(hours=TOKEN_EXPIRY_HOURS),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    """
    Verify and decode a JWT. Raises 401 if invalid or expired.
    Returns the payload dict.
    """
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except JWTError as e:
        raise HTTPException(status_code=401, detail=f"Invalid or expired token: {e}")


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Security(bearer_scheme)
) -> dict:
    """
    FastAPI dependency — extracts and validates the JWT from the
    Authorization: Bearer <token> header on every protected request.
    Returns the decoded payload so routes can access user_id, role, territory.
    """
    return decode_token(credentials.credentials)

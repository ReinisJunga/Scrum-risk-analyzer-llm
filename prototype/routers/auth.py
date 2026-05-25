import os
import time
import logging
import threading
import bcrypt
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, Response, Cookie
from jose import JWTError, jwt
import aiosqlite
from database import get_db
from models import UserRegister, UserLogin
from typing import Any, Optional

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

SECRET_KEY = os.getenv("SECRET_KEY")
IS_PRODUCTION = os.getenv("IS_PRODUCTION", "false").lower() == "true"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 8

# ── Rate limiter ──────────────────────────────────────────────────────────────
# Fixed-window counter ar periodisku tīrīšanu, lai novērstu atmiņas noplūdi.
# Nav piemērots multi-process izvietošanai (katrs process savu kopiju).
_lock = threading.Lock()
_counters: dict[str, int] = {}
_windows: dict[str, float] = {}
_RATE_WINDOW = 300.0   # sekundes
_RATE_MAX = 10          # mēģinājumi uz logu
_CLEANUP_AT = 500       # ierakstu skaits, pie kura sāk tīrīt


def _check_rate_limit(key: str) -> None:
    now = time.monotonic()
    with _lock:
        window_start = _windows.get(key, 0.0)
        if now - window_start > _RATE_WINDOW:
            _counters[key] = 1
            _windows[key] = now
        else:
            _counters[key] = _counters.get(key, 0) + 1
        count = _counters[key]

        # Periodiska tīrīšana — noņem beigtās atslēgas
        if len(_counters) > _CLEANUP_AT:
            expired = [k for k, t in _windows.items() if now - t > _RATE_WINDOW]
            for k in expired:
                _counters.pop(k, None)
                _windows.pop(k, None)

    if count > _RATE_MAX:
        raise HTTPException(
            status_code=429,
            detail="Pārāk daudz mēģinājumu. Mēģiniet vēlreiz pēc 5 minūtēm.",
        )


# ── Paroļu palīgfunkcijas ─────────────────────────────────────────────────────
def _hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def _verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


# ── JWT ───────────────────────────────────────────────────────────────────────
def create_access_token(data: dict[str, Any]) -> str:
    if not SECRET_KEY:
        raise RuntimeError("SECRET_KEY nav iestatīts")
    payload = data.copy()
    payload["exp"] = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


async def get_current_user(
    token: Optional[str] = Cookie(default=None, alias="access_token"),
) -> int:
    if not token:
        raise HTTPException(status_code=401, detail="Nav autentificēts")
    try:
        assert SECRET_KEY, "SECRET_KEY nav iestatīts"
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = payload.get("sub")
        if user_id is None:
            raise HTTPException(status_code=401, detail="Nederīgs tokens")
        return int(user_id)
    except JWTError:
        raise HTTPException(status_code=401, detail="Nederīgs tokens")


# ── Endpointi ─────────────────────────────────────────────────────────────────
@router.get("/me")
async def me(
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
) -> dict[str, Any]:
    row = await db.execute("SELECT username FROM users WHERE id = ?", (user_id,))
    user = await row.fetchone()
    if not user:
        raise HTTPException(status_code=404, detail="Lietotājs nav atrasts")
    return {"id": user_id, "username": user["username"]}


@router.post("/register", status_code=201)
async def register(
    data: UserRegister,
    request: Request,
    db: aiosqlite.Connection = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(f"register_ip:{client_ip}")
    _check_rate_limit(f"register_user:{data.username}")

    existing = await db.execute("SELECT id FROM users WHERE username = ?", (data.username,))
    if await existing.fetchone():
        raise HTTPException(status_code=400, detail="Lietotājvārds jau aizņemts")
    hashed = _hash_password(data.password)
    await db.execute(
        "INSERT INTO users (username, password_hash) VALUES (?, ?)",
        (data.username, hashed),
    )
    await db.commit()
    logger.info("Reģistrēts jauns lietotājs: %s no %s", data.username, client_ip)
    return {"message": "Reģistrācija veiksmīga"}


@router.post("/login")
async def login(
    data: UserLogin,
    request: Request,
    response: Response,
    db: aiosqlite.Connection = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(f"login_ip:{client_ip}")
    _check_rate_limit(f"login_user:{data.username}")

    row = await db.execute("SELECT id, password_hash FROM users WHERE username = ?", (data.username,))
    user = await row.fetchone()
    if not user or not _verify_password(data.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Nepareizs lietotājvārds vai parole")
    token = create_access_token({"sub": str(user["id"])})
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        samesite="lax",
        secure=IS_PRODUCTION,
    )
    logger.info("Pieslēdzās lietotājs id=%s no %s", user["id"], client_ip)
    return {"message": "Pieslēgšanās veiksmīga"}


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie("access_token")
    return {"message": "Izrakstījāties"}

import logging
import aiosqlite
from fastapi import APIRouter, Depends, HTTPException
from database import get_db
from models import LLMConfigIn, LLMConfigOut
from routers.auth import get_current_user
from services.crypto import encrypt_api_key

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/config", tags=["config"])


@router.get("/llm", response_model=LLMConfigOut)
async def get_llm_config(
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    row = await db.execute(
        "SELECT base_url, model, api_key FROM llm_configurations WHERE user_id = ?",
        (user_id,),
    )
    config = await row.fetchone()
    if not config:
        raise HTTPException(status_code=404, detail="LLM konfigurācija nav atrasta")
    return LLMConfigOut(
        base_url=config["base_url"],
        model=config["model"],
        has_api_key=bool(config["api_key"]),
    )


@router.put("/llm")
async def save_llm_config(
    data: LLMConfigIn,
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    # Ja nav jaunas atslēgas — pārbauda vai jau eksistē saglabāta
    if not data.api_key:
        row = await db.execute(
            "SELECT api_key FROM llm_configurations WHERE user_id = ?", (user_id,)
        )
        existing = await row.fetchone()
        if not existing:
            raise HTTPException(status_code=400, detail="API atslēga ir obligāta pirmajā reizē")
        encrypted_key = existing["api_key"]  # patur esošo šifrēto atslēgu
    else:
        encrypted_key = encrypt_api_key(data.api_key)

    await db.execute(
        """
        INSERT INTO llm_configurations (user_id, api_key, base_url, model, updated_at)
        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(user_id) DO UPDATE SET
            api_key = excluded.api_key,
            base_url = excluded.base_url,
            model = excluded.model,
            updated_at = CURRENT_TIMESTAMP
        """,
        (user_id, encrypted_key, data.base_url, data.model),
    )
    await db.commit()
    logger.info("LLM konfigurācija atjaunināta lietotājam id=%s", user_id)
    return {"message": "LLM konfigurācija saglabāta"}

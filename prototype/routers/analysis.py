import json
import logging
import aiosqlite
from fastapi import APIRouter, Depends, HTTPException
from openai import APIError, APIConnectionError, APITimeoutError
from database import get_db
from models import AnalysisRequest, AnalysisSaveRequest, AnalysisOut
from routers.auth import get_current_user
from services.llm import run_analysis, read_file_text, get_llm_config

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/analysis", tags=["analysis"])


async def _fetch_project(project_id: int, user_id: int, db: aiosqlite.Connection):
    row = await db.execute(
        "SELECT project_context_path, risk_register_path FROM projects WHERE id = ? AND user_id = ?",
        (project_id, user_id),
    )
    project = await row.fetchone()
    if not project:
        raise HTTPException(status_code=404, detail="Projekts nav atrasts")
    return project


@router.post("/preview")
async def preview_analysis(
    data: AnalysisRequest,
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    """Palaiž LLM analīzi un atgriež rezultātu BEZ saglabāšanas DB."""
    project = await _fetch_project(data.project_id, user_id, db)
    llm_cfg = await get_llm_config(user_id, db)

    context_text = await read_file_text(project["project_context_path"])
    register_text = await read_file_text(project["risk_register_path"])

    try:
        result = await run_analysis(
            api_key=llm_cfg["api_key"],
            base_url=llm_cfg["base_url"],
            model=llm_cfg["model"],
            story=data.story,
            context_text=context_text,
            register_text=register_text,
        )
    except (APIError, APIConnectionError, APITimeoutError) as e:
        logger.error("LLM API kļūda: %s", e)
        raise HTTPException(status_code=502, detail=f"LLM API kļūda: {e}")
    except (ValueError, json.JSONDecodeError) as e:
        logger.error("LLM atbildes parsēšanas kļūda: %s", e)
        raise HTTPException(status_code=422, detail=f"LLM atbilde nav derīgs JSON: {e}")

    return {"result_json": json.dumps(result, ensure_ascii=False)}


@router.post("", response_model=AnalysisOut, status_code=201)
async def save_analysis(
    data: AnalysisSaveRequest,
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    """Saglabā apstiprinātu analīzi DB."""
    await _fetch_project(data.project_id, user_id, db)

    cur = await db.execute(
        "INSERT INTO analyses (user_id, project_id, story, result_json) VALUES (?, ?, ?, ?) "
        "RETURNING id, project_id, story, result_json, created_at",
        (user_id, data.project_id, data.story, data.result_json),
    )
    row = await cur.fetchone()
    await db.commit()
    if not row:
        raise HTTPException(status_code=500, detail="Analīze netika saglabāta")
    logger.info("Analīze saglabāta id=%s lietotājam id=%s", row["id"], user_id)
    return AnalysisOut.model_validate(dict(row))


@router.get("", response_model=list[AnalysisOut])
async def list_analyses(
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    rows = await db.execute(
        "SELECT id, project_id, story, result_json, created_at FROM analyses "
        "WHERE user_id = ? ORDER BY created_at DESC",
        (user_id,),
    )
    analyses = await rows.fetchall()
    return [AnalysisOut.model_validate(dict(a)) for a in analyses]



@router.delete("/{analysis_id}", status_code=204)
async def delete_analysis(
    analysis_id: int,
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    row = await db.execute(
        "SELECT id FROM analyses WHERE id = ? AND user_id = ?",
        (analysis_id, user_id),
    )
    if not await row.fetchone():
        raise HTTPException(status_code=404, detail="Analīze nav atrasta")
    await db.execute("DELETE FROM analyses WHERE id = ?", (analysis_id,))
    await db.commit()
    logger.info("Analīze id=%s dzēsta lietotājam id=%s", analysis_id, user_id)


@router.get("/{analysis_id}", response_model=AnalysisOut)
async def get_analysis(
    analysis_id: int,
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    row = await db.execute(
        "SELECT id, project_id, story, result_json, created_at FROM analyses WHERE id = ? AND user_id = ?",
        (analysis_id, user_id),
    )
    analysis = await row.fetchone()
    if not analysis:
        raise HTTPException(status_code=404, detail="Analīze nav atrasta")
    return AnalysisOut.model_validate(dict(analysis))

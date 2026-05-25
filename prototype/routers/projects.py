import asyncio
import logging
import os
import re
import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse
from typing import Optional
from database import get_db
from models import ProjectCreate, ProjectOut
from routers.auth import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["projects"])

UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB


def _sanitize_filename(name: str) -> str:
    name = os.path.basename(name)
    name = re.sub(r"[^\w.\-]", "_", name)
    return name[:100] or "upload"


def _write_file_sync(path: str, content: bytes) -> None:
    with open(path, "wb") as f:
        f.write(content)


async def _save_upload(file: UploadFile, user_id: int, prefix: str) -> tuple[str, str]:
    content = await file.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="Fails pārāk liels (maks. 5 MB)")
    safe_name = _sanitize_filename(file.filename or "upload")
    dest_name = f"{user_id}_{prefix}_{safe_name}"
    dest = os.path.join(UPLOAD_DIR, dest_name)
    await asyncio.to_thread(_write_file_sync, dest, content)
    return dest, safe_name


@router.get("", response_model=list[ProjectOut])
async def list_projects(
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    rows = await db.execute(
        "SELECT id, name, project_context_name, risk_register_name, created_at "
        "FROM projects WHERE user_id = ? ORDER BY created_at DESC",
        (user_id,),
    )
    projects = await rows.fetchall()
    return [ProjectOut.model_validate(dict(p)) for p in projects]


@router.post("", response_model=ProjectOut, status_code=201)
async def create_project(
    data: ProjectCreate,
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    cur = await db.execute(
        "INSERT INTO projects (user_id, name) VALUES (?, ?) "
        "RETURNING id, name, project_context_name, risk_register_name, created_at",
        (user_id, data.name),
    )
    row = await cur.fetchone()
    await db.commit()
    if not row:
        raise HTTPException(status_code=500, detail="Projekts netika izveidots")
    logger.info("Izveidots projekts '%s' lietotājam id=%s", data.name, user_id)
    return ProjectOut.model_validate(dict(row))


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(
    project_id: int,
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    row = await db.execute(
        "SELECT id, name, project_context_name, risk_register_name, created_at "
        "FROM projects WHERE id = ? AND user_id = ?",
        (project_id, user_id),
    )
    project = await row.fetchone()
    if not project:
        raise HTTPException(status_code=404, detail="Projekts nav atrasts")
    return ProjectOut.model_validate(dict(project))


@router.put("/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: int,
    name: Optional[str] = Form(default=None),
    project_context: Optional[UploadFile] = File(default=None),
    risk_register: Optional[UploadFile] = File(default=None),
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    row = await db.execute(
        "SELECT id, name, project_context_path, project_context_name, "
        "risk_register_path, risk_register_name FROM projects WHERE id = ? AND user_id = ?",
        (project_id, user_id),
    )
    project = await row.fetchone()
    if not project:
        raise HTTPException(status_code=404, detail="Projekts nav atrasts")

    update_name = name if name else project["name"]
    ctx_path = project["project_context_path"]
    ctx_name = project["project_context_name"]
    reg_path = project["risk_register_path"]
    reg_name = project["risk_register_name"]

    if project_context and project_context.filename:
        ctx_path, ctx_name = await _save_upload(project_context, user_id, f"p{project_id}_ctx")

    if risk_register and risk_register.filename:
        reg_path, reg_name = await _save_upload(risk_register, user_id, f"p{project_id}_reg")

    await db.execute(
        "UPDATE projects SET name=?, project_context_path=?, project_context_name=?, "
        "risk_register_path=?, risk_register_name=? WHERE id=?",
        (update_name, ctx_path, ctx_name, reg_path, reg_name, project_id),
    )
    await db.commit()

    updated = await db.execute(
        "SELECT id, name, project_context_name, risk_register_name, created_at FROM projects WHERE id=?",
        (project_id,),
    )
    row = await updated.fetchone()
    if not row:
        raise HTTPException(status_code=500, detail="Projekts netika atjaunināts")
    return ProjectOut.model_validate(dict(row))


@router.delete("/{project_id}", status_code=204)
async def delete_project(
    project_id: int,
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    row = await db.execute(
        "SELECT project_context_path, risk_register_path FROM projects WHERE id = ? AND user_id = ?",
        (project_id, user_id),
    )
    project = await row.fetchone()
    if not project:
        raise HTTPException(status_code=404, detail="Projekts nav atrasts")

    # Dzēš augšupielādētos failus
    for col in ("project_context_path", "risk_register_path"):
        path = project[col]
        if path and os.path.exists(path):
            try:
                await asyncio.to_thread(os.remove, path)
            except OSError:
                logger.warning("Nevarēja dzēst failu: %s", path)

    # Dzēš analīzes un projektu (CASCADE nav DB, tāpēc manuāli)
    await db.execute("DELETE FROM analyses WHERE project_id = ?", (project_id,))
    await db.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    await db.commit()
    logger.info("Projekts id=%s un tā analīzes dzēstas lietotājam id=%s", project_id, user_id)


async def _get_project_file(
    project_id: int,
    user_id: int,
    db: aiosqlite.Connection,
    path_col: str,
    name_col: str,
) -> tuple[str, str]:
    row = await db.execute(
        f"SELECT {path_col}, {name_col} FROM projects WHERE id = ? AND user_id = ?",
        (project_id, user_id),
    )
    project = await row.fetchone()
    if not project:
        raise HTTPException(status_code=404, detail="Projekts nav atrasts")
    file_path = project[path_col]
    file_name = project[name_col]
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Fails nav augšupielādēts")
    return file_path, file_name


@router.get("/{project_id}/context")
async def download_context(
    project_id: int,
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    path, name = await _get_project_file(
        project_id, user_id, db, "project_context_path", "project_context_name"
    )
    return FileResponse(path, filename=name, media_type="application/octet-stream")


@router.get("/{project_id}/register")
async def download_register(
    project_id: int,
    user_id: int = Depends(get_current_user),
    db: aiosqlite.Connection = Depends(get_db),
):
    path, name = await _get_project_file(
        project_id, user_id, db, "risk_register_path", "risk_register_name"
    )
    return FileResponse(path, filename=name, media_type="application/octet-stream")

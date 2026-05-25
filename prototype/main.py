import logging
import os
from contextlib import asynccontextmanager
from dotenv import load_dotenv

load_dotenv()  # must run before any module that reads env vars is imported

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from database import init_db
from routers import auth, config, projects, analysis

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logging.getLogger("services.llm").setLevel(logging.DEBUG)
logger = logging.getLogger(__name__)

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")


def _validate_config() -> None:
    if not os.getenv("SECRET_KEY"):
        raise RuntimeError(
            "SECRET_KEY nav iestatīts .env failā. "
            "Ģenerē ar: python -c \"import secrets; print(secrets.token_hex(32))\""
        )
    if not os.getenv("FERNET_KEY"):
        raise RuntimeError(
            "FERNET_KEY nav iestatīts .env failā. "
            "Ģenerē ar: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    _validate_config()
    await init_db()
    logger.info("Aplikācija startēta")
    yield
    logger.info("Aplikācija apturēta")


app = FastAPI(title="Risku Analīzes Rīks", lifespan=lifespan)

app.include_router(auth.router)
app.include_router(config.router)
app.include_router(projects.router)
app.include_router(analysis.router)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
async def frontend():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))

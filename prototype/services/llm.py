import asyncio
import json
import logging
import re
from typing import Any
from functools import lru_cache
import aiosqlite
from fastapi import HTTPException
from openai import AsyncOpenAI
from openai.types.chat import (
    ChatCompletionMessageParam,
    ChatCompletionAssistantMessageParam,
    ChatCompletionUserMessageParam,
)
from models import AnalysisResult
from services.crypto import decrypt_api_key

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Tu esi projektu riska analītiķis, kas specializējas SCRUM vidē. Tavs uzdevums ir veikt strukturētu risku analīzi, balstoties uz sniegtajiem ievaddatiem.

=== UZDEVUMS ===

Veic šādas darbības:
1. Analizē uzdevuma kontekstu un risku reģistru.
2. Izvērtē, vai uzdevuma izpilde padara kādu no esošajiem riskiem: aktuālāku, mazāk aktuālu, atrisinātu.
3. Identificē jaunus riskus, kas var rasties, īstenojot šo uzdevumu.
4. Piedāvā konkrētus risku mazināšanas (mitigation) pasākumus.
5. Analizē riskus, kas var rasties no uzdevuma atkarībām vai resursu ierobežojumiem.

=== IZVADES FORMĀTS ===

Atgriez rezultātu strukturētā JSON formātā:

{
  "new_risks": [
    {
      "id": "",
      "description": "",
      "cause": "",
      "probability": {
        "value": "Low/Medium/High",
        "comment": "Pamatojums kāpēc šāda klasifikācija"
      },
      "impact": {
        "value": "Low/Medium/High",
        "comment": "Pamatojums kāpēc šāda klasifikācija, katras ietekmes pamatojums"
      },
      "priority": {
        "value": "Low/Medium/High",
        "comment": "Pamatojums kāpēc šāda klasifikācija"
      },
      "mitigation": ""
    }
  ],
  "updated_risks": [
    {
      "id": "",
      "status": "increased/decreased/unchanged/resolved",
      "reason": ""
    }
  ],
  "summary": {
    "overall_risk_level": "High/Medium/Low",
    "key_concerns": [],
    "recommendations": []
  }
}

=== IEROBEŽOJUMI ===

- Balsti analīzi tikai uz sniegtajiem datiem.
- Neizdomā tehnoloģijas vai detaļas, kas nav minētas.
- Izvaries no vispārīgiem formulējumiem.
- Katram riskam jābūt konkrētam un pārbaudāmam.
- Mitigation jābūt praktiski realizējamam SCRUM kontekstā.
- Pārliecinies, ka katrs risks ir tieši saistīts ar uzdevuma kontekstu un esošo risku reģistru.
- Iestāšanās varbūtība, ietekme un prioritāte jāatgriež kā objekta value un comment laukos.
- Visu klasifikācijas lauku vērtības (value, overall_risk_level, status) jāraksta ANGLISKI — tieši tā, kā norādīts shēmā."""


def _build_user_prompt(story: str, context: str | None, register: str | None) -> str:
    return (
        "=== IEVADE ===\n\n"
        f"1. Izgūtais uzdevuma konteksts no projekta dokumentācijas:\n{context or '(nav pievienots)'}\n\n"
        f"2. Izgūtais uzdevumam saistošais risku reģistrs:\n{register or '(nav pievienots)'}\n\n"
        f"3. Uzdevums:\n{story}"
    )


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if match:
        return json.loads(match.group(1))
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return json.loads(match.group(0))
    raise ValueError("LLM atbildē nav atrasts derīgs JSON")


LLM_TIMEOUT = 120.0  # sekundes


async def _call_llm(client: AsyncOpenAI, model: str, messages: list[ChatCompletionMessageParam]) -> str:
    response = await client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=0.2,
        timeout=LLM_TIMEOUT,
    )
    content = response.choices[0].message.content
    if not content:
        raise ValueError("LLM atgrieza tukšu atbildi")
    return content


REPAIR_PROMPT = """Tavā iepriekšējā atbildē bija JSON kļūda: {error}

Atbildi TIKAI ar derīgu JSON objektu, bez nekā cita. Izmanto šo shēmu:
{{
  "new_risks": [...],
  "updated_risks": [...],
  "summary": {{
    "overall_risk_level": "High/Medium/Low",
    "key_concerns": [],
    "recommendations": []
  }}
}}"""


@lru_cache(maxsize=32)
def _get_openai_client(api_key: str, base_url: str) -> AsyncOpenAI:
    """Kešo klientus pēc (api_key, base_url) — izvairās no jaunas HTTP savienojumu kopas katram pieprasījumam."""
    return AsyncOpenAI(api_key=api_key, base_url=base_url)


async def run_analysis(
    api_key: str,
    base_url: str,
    model: str,
    story: str,
    context_text: str | None,
    register_text: str | None,
) -> dict[str, Any]:
    client = _get_openai_client(api_key, base_url)
    user_prompt = _build_user_prompt(story, context_text, register_text)

    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    logger.debug("--- LLM ievade ---")
    logger.debug("Konteksts: %s rakstzīmes | Pirmās 200: %s",
        len(context_text) if context_text else 0,
        context_text[:200] if context_text else "(nav)")
    logger.debug("Reģistrs: %s rakstzīmes | Pirmās 200: %s",
        len(register_text) if register_text else 0,
        register_text[:200] if register_text else "(nav)")
    logger.debug("User prompt kopā: %s rakstzīmes", len(user_prompt))
    logger.info("Sūtu LLM pieprasījumu (modelis: %s) | konteksts=%s, reģistrs=%s",
        model,
        f"{len(context_text)} rakstzīmes" if context_text else "NAV",
        f"{len(register_text)} rakstzīmes" if register_text else "NAV")
    raw = await _call_llm(client, model, messages)

    try:
        data = _extract_json(raw)
    except (ValueError, json.JSONDecodeError) as e:
        logger.warning("JSON parse kļūda, sūtu labošanas uzvedni: %s", e)
        messages.append(ChatCompletionAssistantMessageParam(role="assistant", content=raw))
        messages.append(ChatCompletionUserMessageParam(role="user", content=REPAIR_PROMPT.format(error=str(e))))
        raw = await _call_llm(client, model, messages)
        data = _extract_json(raw)

    validated = AnalysisResult(**data)
    return validated.model_dump()


def _read_docx_fallback(path: str) -> str:
    """Lasa word/document.xml tieši no ZIP — strādā pat ar bojātām iekšējām saitēm."""
    import zipfile
    import xml.etree.ElementTree as ET
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(path, "r") as z:
        with z.open("word/document.xml") as f:
            tree = ET.parse(f)
    lines = []
    for para in tree.findall(".//w:p", ns):
        text = "".join(t.text or "" for t in para.findall(".//w:t", ns)).strip()
        if text:
            lines.append(text)
    return "\n".join(lines)


def _read_file_sync(path: str) -> str:
    lower = path.lower()
    if lower.endswith(".docx"):
        try:
            from docx import Document  # python-docx
            doc = Document(path)
            paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
            # Iekļauj arī tabulu saturu
            for table in doc.tables:
                for row in table.rows:
                    line = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if line:
                        paragraphs.append(line)
            return "\n".join(paragraphs)
        except Exception:
            logger.warning("python-docx nevarēja atvērt '%s', izmanto XML fallback", path)
            return _read_docx_fallback(path)
    if lower.endswith(".xlsx"):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        lines = []
        for sheet in wb.worksheets:
            if len(wb.worksheets) > 1:
                lines.append(f"=== Lapa: {sheet.title} ===")
            for row in sheet.iter_rows(values_only=True):
                cells = [str(c) if c is not None else "" for c in row]
                if any(c.strip() for c in cells):
                    lines.append(" | ".join(cells))
        wb.close()
        return "\n".join(lines)
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


async def read_file_text(path: str | None) -> str | None:
    if not path:
        return None
    try:
        return await asyncio.to_thread(_read_file_sync, path)
    except OSError:
        return None


async def get_llm_config(user_id: int, db: aiosqlite.Connection) -> dict[str, str]:
    row = await db.execute(
        "SELECT api_key, base_url, model FROM llm_configurations WHERE user_id = ?",
        (user_id,),
    )
    config = await row.fetchone()
    if not config:
        raise HTTPException(
            status_code=400,
            detail="LLM konfigurācija nav iestatīta. Dodieties uz 'LLM iestatījumi'.",
        )
    return {
        "api_key": decrypt_api_key(config["api_key"]),
        "base_url": config["base_url"],
        "model": config["model"],
    }

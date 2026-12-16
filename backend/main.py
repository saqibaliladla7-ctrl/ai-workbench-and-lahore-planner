import csv
import io
import json
import os
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CSV = ROOT / "sample_data" / "sales_demo.csv"
MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5_000


def load_local_env() -> None:
    env_file = ROOT / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip("\"'")
        os.environ.setdefault(key.strip(), value)


load_local_env()

app = FastAPI(title="AI Workbench + Lahore Trip Planner")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.get("/")
async def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/sample.csv")
async def sample_csv():
    return FileResponse(SAMPLE_CSV, media_type="text/csv", filename="sales_demo.csv")


def parse_csv(text: str) -> tuple[list[dict[str, str]], list[str]]:
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="The CSV is empty or has no header row.")
    rows = list(reader)
    if len(rows) > MAX_ROWS:
        raise HTTPException(status_code=413, detail=f"CSV is too large; upload at most {MAX_ROWS} data rows.")
    return rows, reader.fieldnames


def decode_langflow_response(body: dict) -> dict:
    try:
        text = body["outputs"][0]["outputs"][0]["results"]["message"]["text"]
    except (KeyError, IndexError, TypeError) as exc:
        raise HTTPException(
            status_code=502,
            detail="Langflow returned an unexpected response. Check that the flow ends in Chat Output.",
        ) from exc
    try:
        result = json.loads(text)
    except (TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=502,
            detail="Langflow output was not valid JSON. Check the Project Agent and Chat Output wiring.",
        ) from exc
    if not isinstance(result, dict):
        raise HTTPException(status_code=502, detail="Langflow output must be a JSON object.")
    return result


@app.post("/api/submit")
async def submit(
    project: Literal["sales", "travel"] = Form(...),
    question: str = Form(...),
    search: bool = Form(False),
    csv_file: UploadFile | None = File(None),
):
    question = question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Enter a question or request first.")
    if len(question) > 1_500:
        raise HTTPException(status_code=400, detail="Keep the request under 1,500 characters.")

    payload: dict = {
        "project": project,
        "question": question,
        "search_enabled": search,
    }
    if project == "sales":
        if csv_file is not None and csv_file.filename:
            content = await csv_file.read(MAX_UPLOAD_BYTES + 1)
            if len(content) > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail="CSV upload must be 2 MB or smaller.")
            try:
                csv_text = content.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise HTTPException(status_code=400, detail="Save the CSV as UTF-8 and upload it again.") from exc
        else:
            csv_text = SAMPLE_CSV.read_text(encoding="utf-8")
        payload["rows"], payload["columns"] = parse_csv(csv_text)

    langflow_url = os.getenv("LANGFLOW_URL", "http://127.0.0.1:7860").rstrip("/")
    flow_id = os.getenv("LANGFLOW_FLOW_ID", "").strip()
    api_key = os.getenv("LANGFLOW_API_KEY", "").strip()
    if not flow_id or not api_key:
        raise HTTPException(
            status_code=503,
            detail="Langflow is not configured. Set LANGFLOW_FLOW_ID and LANGFLOW_API_KEY in the backend environment.",
        )

    request_body = {
        "input_value": json.dumps(payload, ensure_ascii=False),
        "input_type": "chat",
        "output_type": "chat",
    }
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{langflow_url}/api/v1/run/{flow_id}?stream=false",
                headers={"x-api-key": api_key, "Content-Type": "application/json"},
                json=request_body,
            )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Could not reach Langflow: {exc}") from exc
    if response.is_error:
        detail = response.text[:500] or f"HTTP {response.status_code}"
        raise HTTPException(status_code=502, detail=f"Langflow request failed: {detail}")
    try:
        flow_body = response.json()
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=502, detail="Langflow returned a non-JSON API response.") from exc
    return decode_langflow_response(flow_body)


@app.get("/health")
async def health():
    return {"status": "ok"}

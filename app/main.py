from __future__ import annotations

import io
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import fitz  # PyMuPDF
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "app" / "static"
TEMPLATES_DIR = BASE_DIR / "app" / "templates"
RUNTIME_DIR = BASE_DIR / "runtime"
RUNTIME_DIR.mkdir(exist_ok=True)

app = FastAPI(title="ASN Tool GM")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

MAX_FILES = 100
A4_RATIO = 1 / 1.41421356237  # width / height for portrait
ETA_RE = re.compile(r"ETA\s*[:：]\s*(\d{4}-\d{2}-\d{2})(?:\s+(\d{2}:\d{2}))?")
ASN_RE = re.compile(r"ASN\s*No\s*[:：]\s*([A-Z]{2}\d+)", re.IGNORECASE)
LINE_VALUE_RE = re.compile(r"\b(C1|C2|D2|GP)(?:\s*[- ]?\s*[A-Z0-9]+)?\b", re.IGNORECASE)


@dataclass
class JobFile:
    original_name: str
    asn_no: str
    eta: Optional[datetime]
    category: Optional[str]
    image_relpaths: List[str] = field(default_factory=list)
    error: Optional[str] = None


@dataclass
class JobState:
    id: str
    status: str = "queued"
    progress: int = 0
    total: int = 0
    message: str = "Đang chờ xử lý"
    files: List[JobFile] = field(default_factory=list)
    output_dir: str = ""
    zip_relpaths: Dict[str, str] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)


JOBS: Dict[str, JobState] = {}
JOBS_LOCK = threading.Lock()


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)


def parse_eta(text: str) -> Optional[datetime]:
    match = ETA_RE.search(text)
    if not match:
        return None
    date_part, time_part = match.groups()
    time_part = time_part or "00:00"
    try:
        return datetime.strptime(f"{date_part} {time_part}", "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def parse_asn(text: str, fallback_filename: str) -> str:
    match = ASN_RE.search(text)
    if match:
        return match.group(1).upper()
    stem = Path(fallback_filename).stem
    return safe_name(stem).upper()


def extract_line_values(text: str) -> List[str]:
    normalized = text.replace("\r", "")
    table_anchor = re.search(r"Line\s*No\.?", normalized, flags=re.IGNORECASE)
    if not table_anchor:
        return []
    section = normalized[table_anchor.end():]
    # Stop at total quantity or footer.
    stop_match = re.search(r"Total\s+Quantity|Issued\s+By|Security\s+Confirmed|Received\s+By", section, flags=re.IGNORECASE)
    if stop_match:
        section = section[:stop_match.start()]
    values = [m.group(1).upper() for m in LINE_VALUE_RE.finditer(section)]
    return values


def classify_from_line_values(values: List[str]) -> Optional[str]:
    value_set = set(values)
    if "C2" in value_set:
        return "CPT"
    if "C1" in value_set:
        return "OP"
    if "D2" in value_set or "GP" in value_set:
        return "GP"
    return None


def page_to_a4_png(page: fitz.Page, out_path: Path) -> None:
    matrix = fitz.Matrix(2.4, 2.4)
    pix = page.get_pixmap(matrix=matrix, alpha=False)
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

    current_ratio = img.width / img.height
    if current_ratio > A4_RATIO:
        new_height = int(round(img.width / A4_RATIO))
        canvas = Image.new("RGB", (img.width, new_height), "white")
        top = (new_height - img.height) // 2
        canvas.paste(img, (0, top))
    else:
        new_width = int(round(img.height * A4_RATIO))
        canvas = Image.new("RGB", (new_width, img.height), "white")
        left = (new_width - img.width) // 2
        canvas.paste(img, (left, 0))

    canvas.save(out_path, format="PNG", optimize=True)


def build_zip_name(group: str, eta: Optional[datetime]) -> str:
    if eta:
        return f"{group}_{eta.strftime('%H-%M_%d%m%Y')}.zip"
    return f"{group}_NO_ETA.zip"


def choose_nearest_eta(etas: List[datetime]) -> Optional[datetime]:
    if not etas:
        return None
    return min(etas)


def cleanup_old_jobs(max_age_seconds: int = 60 * 60 * 12) -> None:
    now = time.time()
    stale_ids: List[str] = []
    with JOBS_LOCK:
        for job_id, job in JOBS.items():
            if now - job.created_at > max_age_seconds:
                stale_ids.append(job_id)
        for job_id in stale_ids:
            job = JOBS.pop(job_id)
            if job.output_dir and Path(job.output_dir).exists():
                shutil.rmtree(job.output_dir, ignore_errors=True)


def process_job(job_id: str, file_blobs: List[tuple[str, bytes]]) -> None:
    cleanup_old_jobs()
    with JOBS_LOCK:
        job = JOBS[job_id]
        job.status = "processing"
        job.message = "Đang chuyển PDF sang ảnh"

    base_output = Path(tempfile.mkdtemp(prefix=f"job_{job_id}_", dir=str(RUNTIME_DIR)))
    groups_dir = {name: base_output / name for name in ["CPT", "OP", "GP"]}
    images_dir = base_output / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    for path in groups_dir.values():
        path.mkdir(parents=True, exist_ok=True)

    processed: List[JobFile] = []
    for index, (filename, content) in enumerate(file_blobs, start=1):
        file_record = JobFile(original_name=filename, asn_no="", eta=None, category=None)
        try:
            doc = fitz.open(stream=content, filetype="pdf")
            full_text_parts: List[str] = []
            for page in doc:
                full_text_parts.append(page.get_text("text"))
            full_text = "\n".join(full_text_parts)

            file_record.asn_no = parse_asn(full_text, filename)
            file_record.eta = parse_eta(full_text)
            file_record.category = classify_from_line_values(extract_line_values(full_text))

            if not file_record.category:
                file_record.error = "Không đọc được Line No hợp lệ"
            else:
                file_image_dir = images_dir / file_record.category
                file_image_dir.mkdir(parents=True, exist_ok=True)
                for page_number in range(len(doc)):
                    img_name = f"{file_record.asn_no}_P{page_number + 1}.png"
                    out_path = file_image_dir / img_name
                    page_to_a4_png(doc.load_page(page_number), out_path)
                    target_in_group = groups_dir[file_record.category] / img_name
                    shutil.copy2(out_path, target_in_group)
                    file_record.image_relpaths.append(f"{file_record.category}/{img_name}")
            doc.close()
        except Exception as exc:  # noqa: BLE001
            file_record.error = f"Lỗi xử lý: {exc}"

        processed.append(file_record)
        with JOBS_LOCK:
            job = JOBS[job_id]
            job.files = processed
            job.progress = index
            job.message = f"Đã xử lý {index}/{job.total} PDF"

    zip_relpaths: Dict[str, str] = {}
    for group in ["CPT", "OP", "GP"]:
        files_in_group = [f for f in processed if f.category == group and f.image_relpaths]
        if not files_in_group:
            continue
        nearest_eta = choose_nearest_eta([f.eta for f in files_in_group if f.eta])
        zip_name = build_zip_name(group, nearest_eta)
        zip_path = base_output / zip_name
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            group_folder = groups_dir[group]
            for file_path in sorted(group_folder.glob("*.png")):
                zf.write(file_path, arcname=f"{group}/{file_path.name}")
        zip_relpaths[group] = zip_name

    with JOBS_LOCK:
        job = JOBS[job_id]
        job.status = "done"
        job.progress = job.total
        job.message = "Hoàn tất"
        job.output_dir = str(base_output)
        job.zip_relpaths = zip_relpaths


@app.get("/", response_class=HTMLResponse)
async def home(request: Request) -> HTMLResponse:
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/api/jobs")
async def create_job(background_tasks: BackgroundTasks, files: List[UploadFile] = File(...)) -> JSONResponse:
    if not files:
        raise HTTPException(status_code=400, detail="Vui lòng chọn PDF")
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"Chỉ nhận tối đa {MAX_FILES} PDF mỗi lượt")

    blobs: List[tuple[str, bytes]] = []
    for upload in files:
        if not upload.filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail=f"{upload.filename} không phải PDF")
        blobs.append((upload.filename, await upload.read()))

    job_id = uuid.uuid4().hex[:12]
    state = JobState(id=job_id, total=len(blobs), message="Đã nhận file")
    with JOBS_LOCK:
        JOBS[job_id] = state

    background_tasks.add_task(process_job, job_id, blobs)
    return JSONResponse({"job_id": job_id})


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str) -> JSONResponse:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ")
        payload = {
            "id": job.id,
            "status": job.status,
            "progress": job.progress,
            "total": job.total,
            "message": job.message,
            "files": [
                {
                    "original_name": f.original_name,
                    "asn_no": f.asn_no,
                    "eta": f.eta.strftime("%Y-%m-%d %H:%M") if f.eta else None,
                    "category": f.category,
                    "images": f.image_relpaths,
                    "error": f.error,
                }
                for f in job.files
            ],
            "downloads": {
                group: f"/download/{job.id}/{safe_name(relpath)}" for group, relpath in job.zip_relpaths.items()
            },
        }
    return JSONResponse(payload)


@app.get("/download/{job_id}/{filename}")
async def download_file(job_id: str, filename: str):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job or not job.output_dir:
            raise HTTPException(status_code=404, detail="Không tìm thấy file")
        file_path = Path(job.output_dir) / safe_name(filename)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy file")
    return FileResponse(file_path, filename=file_path.name, media_type="application/zip")


@app.get("/healthz")
async def healthcheck() -> JSONResponse:
    return JSONResponse({"ok": True})

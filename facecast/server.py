"""一日一面相 · 本地服务：网页工作台 + REST API（GPT 可通过 OpenAPI / function calling 操控）。

启动：python app.py   （或双击 start_app.bat）
文档：http://127.0.0.1:8765/docs     OpenAPI：/openapi.json
"""
import datetime as dt
import json
import logging
import os
import queue
import threading
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field, ValidationError

from .config import env, load_config
from .image_gen import IMAGE_EXTS, find_person_image
from .pipeline import STAGES, new_job_dir, new_job_id, produce, publish
from .photo_picker import MAX_BYTES, SelectedPhoto, checked_photo, download_choice, gallery
from .topics import History, append_queue, load_queue, pick_next, TOPICS_FILE
from .uploader import check_ready
from .utils import ROOT, resolve

log = logging.getLogger("facecast")
STATIC = Path(__file__).parent / "static"
OUTPUT = ROOT / "output"
MIN_LEAD = dt.timedelta(hours=4)
MAX_LEAD = dt.timedelta(days=14)

STATUS_LABEL = {
    "queued": "排队中", "running": "制作中", "generated": "已生成（未投稿）", "uploading": "投稿中",
    "uploaded": "已投稿", "scheduled": "已定时", "failed": "失败", "upload_failed": "投稿失败",
    "generating": "未完成",
}


# ---------------------------------------------------------------- 任务管理
def _find_dir(job_id: str) -> Path | None:
    if not job_id or "/" in job_id or "\\" in job_id or ".." in job_id:
        return None
    hits = sorted(OUTPUT.glob(f"{job_id}_*")) or ([OUTPUT / job_id] if (OUTPUT / job_id).is_dir() else [])
    return hits[0] if hits else None


def _parse_time(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            t = dt.datetime.strptime(s.strip(), fmt)
            break
        except ValueError:
            continue
    else:
        raise HTTPException(400, "publish_at 格式应为 'YYYY-MM-DD HH:MM'")
    now = dt.datetime.now()
    if t < now + MIN_LEAD or t > now + MAX_LEAD:
        raise HTTPException(400, "定时发布时间需在 4 小时后、14 天内")
    return t


class _JobLog(logging.Handler):
    def __init__(self, job: dict, thread_id: int):
        super().__init__(logging.INFO)
        self.job, self.thread_id = job, thread_id
        self.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))

    def emit(self, record):
        if record.thread == self.thread_id:
            self.job["logs"].append(self.format(record))
            del self.job["logs"][:-300]


class JobManager:
    """单线程顺序执行（配音/ffmpeg 很吃资源，一次只做一期）。"""

    def __init__(self):
        self.jobs: dict[str, dict] = {}
        self.q: queue.Queue = queue.Queue()
        self.current: str | None = None
        threading.Thread(target=self._worker, daemon=True, name="facecast-worker").start()

    def submit(self, person: str, note: str, do_upload: bool, publish_at: dt.datetime | None,
               photo: SelectedPhoto | None = None) -> dict:
        jid = new_job_id()
        job = {
            "id": jid, "person": person, "note": note, "upload": do_upload,
            "publish_at": publish_at.strftime("%Y-%m-%d %H:%M") if publish_at else None,
            "status": "queued", "stage": None, "error": None, "title": None, "bvid": None,
            "created_at": dt.datetime.now().isoformat(timespec="seconds"), "finished_at": None,
            "dir": str(new_job_dir(person, jid)), "logs": [],
        }
        if photo is not None:
            photo.save(Path(job["dir"]), person)
        self.jobs[jid] = job
        self.q.put(("produce", jid, publish_at))
        return job

    def submit_publish(self, jid: str, publish_at: dt.datetime | None) -> dict:
        job = self.jobs.get(jid) or self._job_from_disk(jid)
        if not job:
            raise HTTPException(404, "找不到这一期")
        if job["status"] in ("queued", "running", "uploading"):
            raise HTTPException(409, "这一期还在处理中")
        if job["status"] in ("uploaded", "scheduled"):
            raise HTTPException(409, "这一期已经投过稿了")
        job.update(status="queued", error=None, upload=True,
                   publish_at=publish_at.strftime("%Y-%m-%d %H:%M") if publish_at else None)
        self.jobs[jid] = job
        self.q.put(("publish", jid, publish_at))
        return job

    def _job_from_disk(self, jid: str) -> dict | None:
        d = _find_dir(jid)
        if not d:
            return None
        h = History().get(d.name) or {}
        meta = _read_json(d / "meta.json")
        person = h.get("topic") or meta.get("topic") or d.name.split("_", 1)[-1]
        status = h.get("status") or ("generated" if meta else "failed")
        return {
            "id": jid, "person": person, "note": h.get("note", ""), "upload": False, "publish_at": None,
            "status": "failed" if status == "generating" else status, "stage": None,
            "error": None, "title": meta.get("title") or h.get("title"), "bvid": h.get("bvid"),
            "created_at": h.get("date"), "finished_at": h.get("uploaded_at"), "dir": str(d), "logs": [],
        }

    def _worker(self):
        tid = threading.get_ident()
        while True:
            kind, jid, publish_at = self.q.get()
            job = self.jobs[jid]
            self.current = jid
            handler = _JobLog(job, tid)
            logging.getLogger("facecast").addHandler(handler)
            try:
                cfg = load_config()  # 每期重新读配置，改了 config.yaml 不用重启
                history = History()
                job_dir = Path(job["dir"])

                def progress(stage: str):
                    job["stage"] = stage
                    job["status"] = "uploading" if stage == "uploading" else "running"

                if kind == "produce":
                    job["status"] = "running"
                    day = history.next_day(int(cfg["channel"]["start_day"]))
                    produce(cfg, history, day, job["person"], note=job["note"], job_dir=job_dir, progress=progress)
                    job["title"] = _read_json(job_dir / "meta.json").get("title")
                    job["status"], job["stage"] = "generated", None
                if job["upload"]:
                    res = publish(cfg, History(), job_dir, publish_at=publish_at, progress=progress)
                    job.update(status="scheduled" if publish_at else "uploaded", bvid=res.get("bvid"),
                               title=res.get("title"), stage=None)
            except Exception as e:  # noqa: BLE001
                log.exception("任务失败")
                job["error"] = str(e)
                job["status"] = "upload_failed" if job.get("stage") == "uploading" else "failed"
            finally:
                job["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
                logging.getLogger("facecast").removeHandler(handler)
                self.current = None

    def queue_position(self, jid: str) -> int | None:
        waiting = [j for j in self.jobs.values() if j["status"] == "queued"]
        ids = [j["id"] for j in sorted(waiting, key=lambda j: j["created_at"])]
        return ids.index(jid) + 1 if jid in ids else None


def _read_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


manager = JobManager()


def _public(job: dict, detail: bool = False) -> dict:
    d = Path(job["dir"])
    jid = job["id"]
    out = {
        "id": jid,
        "person": job["person"],
        "note": job.get("note") or "",
        "status": job["status"],
        "status_label": STATUS_LABEL.get(job["status"], job["status"]),
        "stage": job.get("stage"),
        "stage_label": STAGES.get(job.get("stage") or "", None),
        "queue_position": manager.queue_position(jid),
        "title": job.get("title"),
        "bvid": job.get("bvid"),
        "bilibili_url": f"https://www.bilibili.com/video/{job['bvid']}" if job.get("bvid") else None,
        "publish_at": job.get("publish_at"),
        "error": job.get("error"),
        "created_at": job.get("created_at"),
        "finished_at": job.get("finished_at"),
        "video_url": f"/api/episodes/{jid}/video" if (d / "video.mp4").exists() else None,
        "cover_url": f"/api/episodes/{jid}/cover" if (d / "cover.jpg").exists() else None,
    }
    if detail:
        script = _read_json(d / "script.json")
        meta = _read_json(d / "meta.json")
        out["script_lines"] = [ln for sc in script.get("scenes", []) for ln in sc.get("lines", [])]
        out["desc"] = meta.get("desc")
        out["tags"] = meta.get("tags")
        out["logs"] = job.get("logs", [])[-120:]
    return out


def _all_jobs(limit: int) -> list[dict]:
    jobs = dict(manager.jobs)
    if OUTPUT.exists():
        for d in sorted(OUTPUT.iterdir(), reverse=True):
            if not d.is_dir():
                continue
            jid = d.name.split("_", 1)[0]
            if jid not in jobs and len(jobs) < limit + len(manager.jobs):
                j = manager._job_from_disk(jid)
                if j:
                    jobs[jid] = j
    return sorted(jobs.values(), key=lambda j: j["id"], reverse=True)[:limit]


# ---------------------------------------------------------------- API
_public_url = os.getenv("APP_PUBLIC_URL", "").strip()
app = FastAPI(
    title="一日一面相 API",
    version="1.0.0",
    description="输入人物 → 自动生成 B站「一日一面相」视频（GPT 写稿 + 画像 + 配音 + 剪辑 + 封面），可选自动投稿。",
    servers=[{"url": _public_url}] if _public_url else None,
)


@app.middleware("http")
async def local_workbench(request: Request, call_next):
    if request.url.hostname not in ("127.0.0.1", "localhost"):
        return JSONResponse({"detail": "请通过本机工作台地址访问"}, status_code=403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        cross_origin = origin is not None and origin != str(request.base_url).rstrip("/")
        if cross_origin or request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "请在工作台内执行此操作"}, status_code=403)
    return await call_next(request)


class EpisodeIn(BaseModel):
    person: str = Field(..., min_length=1, max_length=40, description="人物名字，如 曾国藩")
    note: str = Field("", max_length=200, description="可选：本期想重点讲的角度")
    photo_id: str | None = Field(None, pattern=r"^[a-f0-9]{64}$", description="可选：本期的人物候选照片编号。留空自动配图。")
    upload: bool | None = Field(None, description="生成后是否自动投稿到 B站；不填则按 config.yaml 的 upload.enabled（默认自动投稿）")
    publish_at: str | None = Field(None, description="可选：定时发布时间 'YYYY-MM-DD HH:MM'（4 小时后~14 天内）")


class PublishIn(BaseModel):
    publish_at: str | None = Field(None, description="可选：定时发布时间 'YYYY-MM-DD HH:MM'")


class QueueIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=40, description="人物名字")
    note: str = Field("", max_length=200, description="可选：角度")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index():
    return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))


@app.get("/api/health", operation_id="health", summary="服务是否在线（无需鉴权）")
def health():
    return {"ok": True, "time": dt.datetime.now().isoformat(timespec="seconds")}


@app.get("/api/status", operation_id="get_status", summary="查看当前配置与投稿准备情况")
def status():
    cfg = load_config()
    try:
        check_ready(cfg)
        upload_ready, upload_msg = True, "已就绪"
    except Exception as e:  # noqa: BLE001
        upload_ready, upload_msg = False, str(e).splitlines()[0]
    used = History().used_topics()
    return {
        "style": cfg.get("style"),
        "photo_picker_enabled": cfg.get("style") == "kepu" and cfg["kepu"].get("use_person_image", True),
        "text_model": cfg["openai"]["text_model"],
        "reasoning_effort": cfg["openai"].get("reasoning_effort"),
        "image_model": cfg["openai"]["image_model"],
        "tts": cfg["tts"]["provider"],
        "api_key_configured": bool(env("API_KEY")),
        "auto_upload_enabled": bool(cfg["upload"]["enabled"]),
        "upload_ready": upload_ready,
        "upload_message": upload_msg,
        "queue_pending": [q["name"] for q in load_queue() if q["name"] not in used],
        "working_on": manager.current,
    }


@app.post("/api/episodes", operation_id="create_episode", summary="输入人物，开始制作一期视频",
          description="提交后立即返回任务；制作约 2~5 分钟，用 get_episode 轮询进度。")
def create_episode(body: EpisodeIn):
    return _submit_episode(body)


def _submit_episode(body: EpisodeIn, photo: SelectedPhoto | None = None):
    person = body.person.strip()
    if not person:
        raise HTTPException(422, "请输入人物姓名")
    publish_at = _parse_time(body.publish_at)
    cfg = load_config()
    if (body.photo_id or photo is not None) and (cfg.get("style") != "kepu" or not cfg["kepu"].get("use_person_image", True)):
        raise HTTPException(400, "当前配置未启用人物照片")
    if body.photo_id:
        if photo is not None:
            raise HTTPException(400, "本期只选一张照片")
        try:
            photo = download_choice(cfg, person, body.photo_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(502, "所选照片暂时无法下载，可以重试或切回自动配图。") from exc
    do_upload = body.upload if body.upload is not None else bool(cfg["upload"]["enabled"])
    job = manager.submit(person, body.note.strip(), do_upload or bool(publish_at), publish_at, photo=photo)
    return _public(job)


@app.get("/api/photo-options", summary="按人物查看候选照片")
def photo_options(person: str = Query(min_length=1, max_length=40)):
    try:
        result = gallery(load_config(), person.strip())
    except (ValueError, OSError) as exc:
        raise HTTPException(502, "候选照片暂时无法加载，可以重试或使用自动配图。") from exc
    return {"name": result["name"], "photos": [{k: row[k] for k in ("id", "file", "url", "page", "license", "artist")}
                                              for row in result["photos"]]}


@app.post("/api/episodes/with-photo", summary="用本地照片制作一期")
def create_episode_with_photo(episode: str = Form(...), file: UploadFile = File(...)):
    try:
        body = EpisodeIn.model_validate_json(episode)
        photo = checked_photo(file.file.read(MAX_BYTES + 1), {"origin": "local"})
    except ValidationError as exc:
        raise HTTPException(422, "请检查人物、角度和发布时间。") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _submit_episode(body, photo)


@app.get("/api/episodes", operation_id="list_episodes", summary="最近的任务/作品列表")
def list_episodes(limit: int = 20):
    return [_public(j) for j in _all_jobs(max(1, min(limit, 100)))]


@app.get("/api/episodes/{episode_id}", operation_id="get_episode", summary="查看某一期的进度、文案、日志")
def get_episode(episode_id: str):
    job = manager.jobs.get(episode_id) or manager._job_from_disk(episode_id)
    if not job:
        raise HTTPException(404, "找不到这一期")
    return _public(job, detail=True)


@app.post("/api/episodes/{episode_id}/publish", operation_id="publish_episode",
          summary="把已生成的一期投稿到 B站（可定时）")
def publish_episode(episode_id: str, body: PublishIn | None = None):
    publish_at = _parse_time(body.publish_at if body else None)
    return _public(manager.submit_publish(episode_id, publish_at))


@app.get("/api/episodes/{episode_id}/video", include_in_schema=False)
def episode_video(episode_id: str):
    d = _find_dir(episode_id)
    if not d or not (d / "video.mp4").exists():
        raise HTTPException(404, "视频还没生成")
    return FileResponse(d / "video.mp4", media_type="video/mp4")


@app.get("/api/episodes/{episode_id}/cover", include_in_schema=False)
def episode_cover(episode_id: str):
    d = _find_dir(episode_id)
    if not d or not (d / "cover.jpg").exists():
        raise HTTPException(404, "封面还没生成")
    return FileResponse(d / "cover.jpg", media_type="image/jpeg")


@app.get("/api/queue", operation_id="get_queue", summary="查看待发人物队列（每日定时任务按顺序取）")
def get_queue():
    used = History().used_topics()
    cfg = load_config()
    return [{"name": q["name"], "note": q["note"], "has_portrait": bool(find_person_image(cfg, q["name"]))}
            for q in load_queue() if q["name"] not in used]


@app.post("/api/queue", operation_id="add_to_queue", summary="往人物队列末尾加一个人")
def add_to_queue(body: QueueIn):
    name = body.name.strip()
    if name in {q["name"] for q in load_queue()}:
        raise HTTPException(409, f"{name} 已在队列中")
    append_queue(name, body.note.strip())
    return get_queue()


@app.delete("/api/queue/{name}", operation_id="remove_from_queue", summary="从人物队列删除一个人")
def remove_from_queue(name: str):
    lines = TOPICS_FILE.read_text(encoding="utf-8").splitlines() if TOPICS_FILE.exists() else []
    keep = [ln for ln in lines if ln.strip().startswith("#") or
            ln.replace("｜", "|").split("|")[0].strip() != name]
    if len(keep) == len(lines):
        raise HTTPException(404, f"{name} 不在队列中")
    TOPICS_FILE.write_text("\n".join(keep) + "\n", encoding="utf-8")
    return get_queue()


@app.post("/api/queue/next", operation_id="produce_next_in_queue", summary="立即制作队列里的下一个人")
def produce_next(upload: bool | None = None):
    nxt = pick_next(load_queue(), History().used_topics())
    if not nxt:
        raise HTTPException(404, "人物队列是空的")
    do_upload = upload if upload is not None else bool(load_config()["upload"]["enabled"])
    return _public(manager.submit(nxt["name"], nxt["note"], do_upload, None))


@app.post("/api/portraits/{name}", operation_id="upload_portrait",
          summary="上传某个人物的画像/照片（之后制作时自动人脸裁剪+高清，代替看板娘）")
async def upload_portrait(name: str, file: UploadFile = File(...)):
    ext = Path(file.filename or "").suffix.lower() or ".jpg"
    if ext not in IMAGE_EXTS:
        raise HTTPException(400, f"不支持的图片格式：{ext}")
    name = "".join(ch for ch in name if ch not in '\\/:*?"<>|').strip()
    d = resolve(load_config()["kepu"].get("person_image_dir") or "assets/people")
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob(f"{name}.*"):
        old.unlink()
    data = await file.read()
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(400, "图片太大（>25MB）")
    (d / f"{name}{ext}").write_bytes(data)
    return {"ok": True, "name": name, "saved": f"{name}{ext}"}


@app.get("/api/openapi-for-gpt", include_in_schema=False)
def openapi_for_gpt():
    """给 ChatGPT「GPTs → Actions」导入用（需要设置 APP_PUBLIC_URL 为公网 https 地址）。"""
    return app.openapi()


def wait_idle(timeout: float = 3600) -> None:
    """测试用：等所有任务做完。"""
    end = time.time() + timeout
    while time.time() < end:
        if manager.q.empty() and manager.current is None:
            return
        time.sleep(0.5)

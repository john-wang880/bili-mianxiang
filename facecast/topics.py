import datetime as dt
import json
import os
from pathlib import Path

from .utils import ROOT

TOPICS_FILE = ROOT / "data" / "topics.txt"
HISTORY_FILE = ROOT / "data" / "history.json"

PUBLISHED = ("uploaded", "scheduled")


def load_queue(path: Path = TOPICS_FILE) -> list[dict]:
    """读取人物队列，每行 "人名" 或 "人名 | 角度说明"。"""
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, note = line.replace("｜", "|").partition("|")
        if name.strip():
            out.append({"name": name.strip(), "note": note.strip()})
    return out


def load_topic_pool(path: Path = TOPICS_FILE) -> list[str]:
    return [q["name"] for q in load_queue(path)]


def append_queue(name: str, note: str = "", path: Path = TOPICS_FILE) -> None:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if text and not text.endswith("\n"):
        text += "\n"
    text += f"{name} | {note}\n" if note else f"{name}\n"
    path.write_text(text, encoding="utf-8")


class History:
    """data/history.json：记录每一期的主题、状态、BV号，避免重复选题和重复投稿。"""

    def __init__(self, path: Path = HISTORY_FILE):
        self.path = path
        self.entries: list[dict] = []
        if path.exists():
            self.entries = json.loads(path.read_text(encoding="utf-8") or "[]")

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.entries, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def published(self) -> list[dict]:
        return [e for e in self.entries if e.get("status") in PUBLISHED]

    def used_topics(self) -> set[str]:
        return {e["topic"] for e in self.published() if e.get("topic")} | {
            e["pool_topic"] for e in self.published() if e.get("pool_topic")
        }

    def next_day(self, start_day: int) -> int:
        days = [e.get("day", 0) for e in self.published()]
        return max(days, default=start_day - 1) + 1

    def published_on(self, date: dt.date, *, include_extras: bool = True) -> dict | None:
        """当天是否已经投过稿（定时发布的按发布日期算）。"""
        for e in self.published():
            if not include_extras and e.get("extra_release"):
                continue
            if e.get("publish_date", e.get("date")) == date.isoformat():
                return e
        return None

    def upsert(self, job_id: str, **fields) -> dict:
        # 工作台与独立日更进程可能同时运行，每次在同一文件锁内合并最新记录。
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(".lock").open("a+b") as lock:
            lock.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
            self.entries = History(self.path).entries
            return self._upsert_locked(job_id, **fields)

    def _upsert_locked(self, job_id: str, **fields) -> dict:
        for e in self.entries:
            if e.get("job_id") == job_id:
                e.update(fields)
                break
        else:
            e = {"job_id": job_id, **fields}
            self.entries.append(e)
        self.save()
        return e

    def get(self, job_id: str) -> dict | None:
        return next((e for e in self.entries if e.get("job_id") == job_id), None)


def pick_next(queue: list[dict], used: set[str]) -> dict | None:
    for q in queue:
        if q["name"] not in used:
            return q
    return None

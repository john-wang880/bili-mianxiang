"""北京时间日更。计划任务直接调用本模块，无需打开工作台或 Codex。"""
import argparse
import datetime as dt
import hashlib
import json
import logging
import os
import sys
from pathlib import Path
from urllib.error import HTTPError

from .config import load_config
from .photo_picker import choose_photo, gallery
from .pipeline import new_job_dir, produce, publish
from .real_image import _get
from .llm import get_client
from .research import EN_API, _name_key, _url_key, _wiki
from .topics import History, load_queue, pick_next
from .uploader import check_ready
from .utils import ROOT, setup_logging

BEIJING = dt.timezone(dt.timedelta(hours=8))
DAILY_DIR = ROOT / "data" / "daily"
FIELDS = (
    ("AI", ("Artificial intelligence researchers", "Machine learning researchers")),
    ("商业", ("American technology chief executives", "Businesspeople in software")),
    ("游戏", ("Japanese video game designers", "American video game designers")),
)
log = logging.getLogger("facecast")


def read_record(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def write_record(path, record, phase):
    record["phase"] = phase
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def search_web(cfg, date, field, history, used):
    response = get_client().with_options(timeout=180, max_retries=1).responses.create(
        model=cfg["openai"]["text_model"], tools=[{"type": "web_search"}], tool_choice="required",
        include=["web_search_call.action.sources"],
        instructions="用联网搜索从指定行业选三位有公开传记和真实照片的不同人物。优先有中文维基条目、有辨识度、近期因可核实的作品或项目受到关注、有清楚单人照的人物。按这些条件综合排序。"
        "每人找一份能辨认本人及代表项目的机构传记、权威采访或作品资料。排除已发人物及其别名。"
        "输出 JSON 对象，people 数组内含 name 中文常用名、original 原名、note 一句具体选题角度、"
        "source 本次打开的来源网页原始网址。不要捏造资料，不要输出 Markdown。",
        input=json.dumps({"日期": str(date), "领域": field, "已发": sorted(history.used_topics())}, ensure_ascii=False))
    sources = set()
    for item in response.output:
        if item.type == "web_search_call" and item.status == "completed":
            action = item.action
            sources.update(_url_key(x.url) for x in (getattr(action, "sources", None) or []))
            sources.add(_url_key(getattr(action, "url", None)))
        for part in getattr(item, "content", []) or []:
            sources.update(_url_key(getattr(x, "url", None)) for x in getattr(part, "annotations", []) or [])
    text = response.output_text or ""
    data, _ = json.JSONDecoder().raw_decode(text[text.index("{"):])
    for row in data["people"]:
        name, original, note, url = (str(row.get(k) or "").strip() for k in ("name", "original", "note", "source"))
        if name and original and note and _url_key(url) and _url_key(url) in sources and not {_name_key(name), _name_key(original)} & used:
            return {"person": name, "field": field, "source": url, "note": f"{original}；{note} 资料：{url}"}
    raise RuntimeError("联网搜索尚未返回可核实的新人物")


def _rank(page, date):
    # 近七个有记录的自然日的条目浏览量代表关注度。只用于排序，不作为人物资料。
    views = sorted((page.get("pageviews") or {}).items())[-7:]
    hits = sum(v for _,v in views if isinstance(v,int))
    reach = page.get("length") or 0
    stable = hashlib.sha256(f"{date}:{page['title']}".encode()).digest()
    return (-hits, -reach, stable)


def discover(cfg, date, history):
    used = {_name_key(n) for n in history.used_topics()}
    used_ids = set()
    for entry in history.published():
        if entry.get("path"):
            script = read_record(Path(entry["path"]) / "script.json")
            wiki = script.get("research", {}).get("wiki", {})
            used.update(_name_key(n) for n in wiki.get("names", []))
            qid = wiki.get("qid")
            if qid:
                used_ids.add(qid)
    queue = [q for q in load_queue() if _name_key(q["name"]) not in used]
    if choice := pick_next(queue, history.used_topics()):
        return {"person": choice["name"], "note": choice["note"], "source": "queue"}
    offset = date.toordinal() % len(FIELDS)
    for field, categories in FIELDS[offset:] + FIELDS[:offset]:
        for category in categories:
            try:
                # 优先近期有读者关注、有中文条目、身份和照片可核的人物。
                pages = _get(EN_API, {"action": "query", "generator": "categorymembers",
                    "gcmtitle": "Category:" + category, "gcmtype": "page", "gcmnamespace": 0,
                    "gcmlimit": 50, "prop": "langlinks|pageprops|info|pageviews", "lllang": "zh", "lllimit": "max", "pvipdays": 7}).get("query", {}).get("pages", [])
                pages.sort(key=lambda p: _rank(p, date))
                for page in pages:
                    qid = page.get("pageprops", {}).get("wikibase_item")
                    links = page.get("langlinks", [])
                    if not links or not qid or qid in used_ids:
                        continue
                    title = links[0]["title"]
                    wiki = _wiki(title, "zh")
                    if wiki.get("qid") != qid or not wiki.get("birth") or used.intersection(map(_name_key, wiki["names"])):
                        continue
                    if not gallery(cfg, title)["photos"]:
                        continue
                    person = wiki["name"]
                    return {"person": person, "wiki_title": title, "qid": qid, "field": field,
                            "source": wiki["url"], "note": f"{field}领域的{person}（{page['title']}）。围绕有来源的代表作品、项目或商业决策展开。"}
            except HTTPError as err:
                if err.code == 429:
                    log.info("百科接口限流，本次改用工作流自带的网页搜索")
                    return search_web(cfg, date, FIELDS[offset][0], history, used)
                log.warning("候选分类暂不可用：%s（HTTP %d）", category, err.code)
            except (OSError, ValueError) as err:
                log.warning("候选分类暂不可用：%s（%s）", category, type(err).__name__)
    return search_web(cfg, date, FIELDS[offset][0], history, used)


def run(cfg, now, directory=DAILY_DIR):
    if not cfg["upload"]["enabled"]:
        log.info("自动投稿已关闭")
        return
    date = now.date()
    if now.hour >= 20:
        log.info("当天晚七点的投稿时段已结束")
        return
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "runner.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            log.info("已有日更任务在运行")
            return
        path = directory / f"{date}.json"
        record = read_record(path)
        history = History()
        published = history.published_on(date, include_extras=False)
        if published and record.get("phase") == "submitting" and Path(record["folder"]).name == published.get("job_id"):
            record.update(title=published.get("title"), bvid=published.get("bvid"))
            write_record(path, record, "submitted")
        if record.get("phase") == "submitted" or published:
            log.info("今天已有投稿记录")
            return
        if record.get("phase") == "submitting":
            raise RuntimeError("上次投稿回执不明确，已保留现场以避免重复发布")
        if not record:
            record = discover(cfg, date, history)
            record["folder"] = str(new_job_dir(record["person"]))
            write_record(path, record, "preparing")
        folder = Path(record["folder"])
        if record.get("qid") and (record["phase"] != "ready" or not (folder / "meta.json").is_file()):
            cfg["content"].setdefault("person_aliases", {})[record["person"]] = {
                "qid": record["qid"], "title": record["wiki_title"], "display_name": record["person"], "name_source": record["source"]}
            if not (folder / "selected-photo.json").exists():
                if not choose_photo(cfg, record["person"], record["qid"], folder):
                    raise RuntimeError("目前没有可用的本人单人肖像")
        if record["phase"] != "ready" or not all((folder / n).is_file() for n in ("video.mp4", "cover.jpg", "meta.json")):
            day = history.next_day(int(cfg["channel"]["start_day"]))
            produce(cfg, history, day, record["person"], note=record["note"], job_dir=folder)
            if record["source"] != "queue":
                script = read_record(folder / "script.json")
                actual = script.get("research", {}).get("wiki", {}).get("qid")
                if not actual or (record.get("qid") and actual != record["qid"]) or not script.get("portrait_source"):
                    # 下次仍在原任务目录中重做核查，保留本次结果备查。
                    (folder / "script.json").replace(folder / "script.unverified.json")
                    raise RuntimeError("本期人物身份或真实照片尚未核实")
            write_record(path, record, "ready")
        current = dt.datetime.now(BEIJING)
        if current.date() != date or current.hour != 19:
            log.info("日更成片已就绪，等待北京时间 19:00")
            return
        history = History()
        if history.published_on(date, include_extras=False):
            return
        check_ready(cfg)
        write_record(path, record, "submitting")
        result = publish(cfg, history, folder)
        if (history.get(folder.name) or {}).get("publish_date") != date.isoformat():
            history.upsert(folder.name, publish_date=date.isoformat())
        record.update(title=result["title"], bvid=result.get("bvid"))
        write_record(path, record, "submitted")
        log.info("晚七点投稿完成：%s %s", record["title"], record.get("bvid") or "")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="在线验证自动选题，不保存选题、不生成或投稿")
    args = parser.parse_args()
    setup_logging()
    cfg = load_config()
    now = dt.datetime.now(BEIJING)
    if args.preview:
        print(json.dumps(discover(cfg, now.date(), History()), ensure_ascii=False))
    else:
        run(cfg, now)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("日更工作流失败")
        sys.exit(1)

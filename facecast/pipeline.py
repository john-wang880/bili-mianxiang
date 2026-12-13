"""把各模块串成完整流程：人物 → 文案 → 画像 → 配音 → 视频 → 封面 → 投稿。"""
import datetime as dt
import hashlib
import json
import logging
from pathlib import Path
from typing import Callable

from .classic_evidence import first_person
from .editorial import observe
from .cover import make_cover, make_cover_kepu
from .image_gen import ensure_character, fallback_card, find_person_image, generate_images
from .portrait import ai_retouch, analyze_image, generate_ai_portrait, prepare_portrait
from .portrait_copy import balance, in_range, source_note
from .real_image import credit_line, fetch_real_image, load_frozen_portrait
from .render import render_video, render_video_kepu
from .script_gen import COPY_RULE, defensive_excerpt, generate_script, reusable_copy
from .topics import History
from .tts import synthesize
from .uploader import clean_tags, upload
from .utils import ROOT, resolve

log = logging.getLogger("facecast")

Progress = Callable[[str], None] | None

STAGES = {
    "script": "写文案",
    "portrait": "准备画像",
    "tts": "配音",
    "render": "合成视频",
    "cover": "做封面",
    "uploading": "投稿中",
}


def new_job_id() -> str:
    """纯 ASCII 的任务 ID，如 20261125-234512-a1b2（方便 API / GPT 调用）。"""
    import secrets

    return dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


def new_job_dir(person: str, job_id: str | None = None) -> Path:
    """输出目录 = 任务ID_人名，例如 output/20261125-234512-a1b2_曾国藩。"""
    safe = "".join(ch for ch in person if ch not in '\\/:*?"<>|').strip() or "人物"
    return ROOT / "output" / f"{job_id or new_job_id()}_{safe}"


def _pick_visual(cfg: dict, script: dict, job_dir: Path, mock: bool) -> Path:
    """用本期原图制作人像。缺少人物图时使用文字卡。"""
    k = cfg["kepu"]
    done = job_dir / "portrait.png"
    if k.get("use_person_image", True):
        research = script.get("research")
        name = research["name"] if research else script["topic"]
        if research:
            key = script.get("portrait_asset")
            real = find_person_image(cfg, key) if key else None
            if script.get("portrait_source"):
                real = load_frozen_portrait(script["portrait_source"], job_dir, real)
        else:
            real = find_person_image(cfg, name)
            if not real and k.get("real_image_auto", True) and not mock:
                real = fetch_real_image(name, resolve(k.get("person_image_dir") or "assets/people"))
        if real:
            source_hash = hashlib.sha256(real.read_bytes()).hexdigest()
            cache_file = job_dir / "portrait.cache.json"
            inputs = [source_hash, name, mock, k.get("crop_face", True), k.get("ai_retouch", True),
                      k.get("retouch_paintings", False), cfg["openai"].get("generate_images", True),
                      cfg["openai"].get("image_model"), cfg["openai"].get("image_quality")]
            if done.is_file() and cache_file.is_file():
                try:
                    cached = json.loads(cache_file.read_text(encoding="utf-8"))
                    if cached.get("inputs") == inputs and cached.get("sha256") == hashlib.sha256(done.read_bytes()).hexdigest():
                        return done
                except (OSError, ValueError):
                    pass
            log.info("使用真实画像：%s（人脸裁剪 + 高清）", real.name)
            info = None
            if not mock:
                try:  # GPT 视觉定位本人的脸 + 判断照片/绘画
                    info = (observe(cfg, real, job_dir, script["portrait_source"], name)
                            if script.get("portrait_source") else analyze_image(cfg, real, name))
                    log.info("画像分析：%s，脸部框 %s", "绘画" if info and info["kind"] == "painting" else "照片",
                             info and info["face"])
                except Exception as e:  # noqa: BLE001
                    log.warning("画像分析失败，改用本地人脸检测：%s", type(e).__name__)
            cropped = prepare_portrait(real, job_dir / "portrait_crop.png", crop_face=k.get("crop_face", True),
                                       hint=info["face"] if info else None)
            is_painting = bool(info and info["kind"] == "painting")
            if is_painting and not k.get("retouch_paintings", False):
                log.info("古画不做 AI 修图（避免改变画风），只做高清锐化")
            elif k.get("ai_retouch", True) and not mock and cfg["openai"].get("generate_images", True):
                try:
                    fixed = ai_retouch(cfg, cropped, job_dir / "portrait_retouch.png")
                    log.info("AI 修图完成（%s）", cfg["openai"]["image_model"])
                    prepare_portrait(fixed, cropped, crop_face=False)
                except Exception as e:  # noqa: BLE001
                    log.warning("AI 修图失败，使用未修图版本：%s", type(e).__name__)
            cropped.replace(done)
            cache_file.write_text(json.dumps({"inputs": inputs, "sha256": hashlib.sha256(done.read_bytes()).hexdigest()}),
                                  encoding="utf-8")
            return done
        if k.get("ai_portrait", False) and not mock and cfg["openai"].get("generate_images", True):
            try:
                raw = generate_ai_portrait(cfg, script, job_dir / "portrait_raw.png")
                log.info("AI 画像生成完成（%s）", cfg["openai"]["image_model"])
                return prepare_portrait(raw, done, crop_face=k.get("crop_face", True))
            except Exception as e:  # noqa: BLE001
                log.warning("AI 画像生成失败，改用文字卡：%s", e)
        card = job_dir / "portrait_unavailable.png"
        fallback_card(cfg, "暂无可核实画像", 0, card, square=True)
        return card
    return ensure_character(cfg, allow_api=not mock)


def _save_script(path: Path, script: dict) -> None:
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    pending.replace(path)


def _timing_notes(cached):
    """配音后改稿只回传本期成稿正文，不重复传片头、研究档或素材元数据。"""
    feedback = (cached or {}).get("timing_feedback", "")
    if not feedback or cached.get("fact_review", {}).get("status") not in ("passed", "skipped"):
        return feedback
    paragraphs = ["".join(sc["lines"]) for sc in cached.get("scenes", [])
                  if sc.get("section") in ("intro", "portrait", "life")]
    if not paragraphs:
        return feedback
    return feedback + "\n本期上版旁白（仅作修改底稿）\n" + "\n".join(paragraphs)


def produce(cfg: dict, history: History, day: int, person: str, note: str = "", mock: bool = False,
            job_dir: Path | None = None, progress: Progress = None) -> Path:
    """生成一期视频（支持断点续跑：已生成的文案/画像/配音会直接复用）。"""
    step = progress or (lambda s: None)
    job_dir = job_dir or new_job_dir(person)
    job_dir.mkdir(parents=True, exist_ok=True)
    job_id = job_dir.name
    log.info("===== %s%s，目录：%s =====", person, f"（{note}）" if note else "", job_dir)
    history.upsert(job_id, day=day, topic=person, pool_topic=person, note=note,
                   date=dt.date.today().isoformat(), status="generating", path=str(job_dir))

    kepu = cfg.get("style", "kepu") == "kepu"
    if mock:
        cfg = {**cfg, "openai": {**cfg["openai"], "generate_images": False}}
    script_file = job_dir / "script.json"
    cached = json.loads(script_file.read_text(encoding="utf-8")) if script_file.exists() else None
    structure = None
    for attempt in range(2):
        step("script")
        if cached and (not first_person(cached) and not defensive_excerpt(cached) if mock else reusable_copy(cfg, cached)):
            script = cached
        elif mock:
            from .mock import MOCK_SCRIPT, MOCK_SCRIPT_CINEMATIC
            script = json.loads(json.dumps(MOCK_SCRIPT if kepu else MOCK_SCRIPT_CINEMATIC))
        else:
            script = generate_script(cfg, day, person, note, job_dir=job_dir,
                                     timing_feedback=_timing_notes(cached))
        if first_person(script):
            raise ValueError("稿件含第一人称，暂不能进入配音和字幕。")
        if script is not cached:
            if not mock:
                script["copy_rule"] = COPY_RULE
            _save_script(script_file, script)

        step("portrait")
        if kepu:
            visual = _pick_visual(cfg, script, job_dir, mock)
            if not mock and visual.name != "portrait.png":
                raise ValueError("本期已核肖像暂不可用，请恢复所选照片。")
        else:
            images = generate_images(cfg, script, job_dir)

        step("tts")
        lines = [ln for sc in script["scenes"] for ln in sc["lines"]]
        audio = synthesize(cfg, lines, job_dir)
        if mock or not kepu:
            break
        timing = balance(script, "", [duration for _, duration in audio])
        total = sum(seconds for _,seconds in audio)
        target = cfg["content"]["target_seconds"]
        tolerance = round(target / 11)
        on_target = abs(total - target) <= tolerance
        if in_range(timing) and (on_target or attempt):
            structure = {"text_share": balance(script, ""), "audio_share": timing,
                         "seconds": round(total, 3), "on_target": on_target}
            if not on_target:
                log.warning("本期时长 %.1f 秒，保留已核内容，不拉伸音频或堆字。", total)
            break
        feedback = (f"上版实际时长 {total:.1f} 秒，肖像占 {timing['portrait']:.1%}，生平含年份占 {timing['life']:.1%}。"
                    f"按约75%和25%调整。按实测语速将总字数调整为上版的 {target/total:.0%}，避免凑字和重复。")
        script["timing_feedback"] = feedback
        _save_script(script_file, script)
        if attempt:
            raise ValueError(feedback)
        cached = script

    # 4) 视频 + 5) 封面
    step("render")
    if kepu:
        video = render_video_kepu(cfg, job_dir, script, visual, audio)
        step("cover")
        cover = make_cover_kepu(cfg, visual, script["topic"], job_dir / "cover.jpg")
    else:
        video = render_video(cfg, job_dir, script, images, audio, day)
        step("cover")
        cover = make_cover(cfg, images[0], script.get("cover_text") or script["topic"], day, job_dir / "cover.jpg")

    # 6) 投稿信息
    desc = script.get("desc") or script["title"]
    if "本视频由AI辅助创作" not in desc:  # AI 生成内容标识（法规要求，只是一句说明）
        desc += "\n本视频由AI辅助创作。"
    if structure:
        desc += "\n参考资料\n" + source_note(script)
    if kepu and visual.name == "portrait.png":
        if script.get("portrait_source"):
            credit = script["portrait_source"].get("credit", "")
        else:
            credit = credit_line(script.get("portrait_asset") or script["topic"],
                                 resolve(cfg["kepu"].get("person_image_dir") or "assets/people"))
        if credit:
            desc += "\n" + credit
    music_credit = cfg["video"].get("bgm_credit") if cfg["video"].get("bgm_file") else None
    if music_credit:
        desc = desc[:max(0, 1999 - len(music_credit))].rstrip() + "\n" + music_credit
    meta = {
        "day": day,
        "day_in_video": not kepu,  # cinematic 风格把期数画进了视频
        "topic": script["topic"],
        "pool_topic": person,
        "headline": script["title"],
        "title": make_title(cfg, day, script["topic"], script["title"]),
        "desc": desc,
        "tags": clean_tags(script.get("tags", []), cfg["upload"].get("extra_tags", [])),
        "video": video.name,
        "cover": cover.name,
    }
    if structure:
        meta["ai_generated"] = True
        meta["narration_structure"] = structure
        timeline = json.loads((job_dir/"render"/"captions.json").read_text(encoding="utf8"))
        meta["caption_count"] = len(timeline)
        meta["book_excerpts"] = list(dict.fromkeys(c["scan"] for c in timeline if c["scan"]))
    (job_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    history.upsert(job_id, topic=script["topic"], title=meta["title"], status="generated")
    log.info("生成完成：%s", meta["title"])
    return job_dir


def make_title(cfg: dict, day: int, topic: str, headline: str) -> str:
    ch = cfg["channel"]
    return ch["title_template"].format(series=ch["series_name"], day=day, title=headline, topic=topic)[:80]


def publish(cfg: dict, history: History, job_dir: Path, publish_at: dt.datetime | None = None,
            progress: Progress = None) -> dict:
    (progress or (lambda s: None))("uploading")
    meta_file = job_dir / "meta.json"
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    if not meta.get("day_in_video") and not meta.get("day_locked"):
        # 期数只在标题里：投稿时按已发数量重新编号，避免生成了没发的期数占号
        day = history.next_day(int(cfg["channel"]["start_day"]))
        meta["day"] = day
        meta["title"] = make_title(cfg, day, meta["topic"], meta.get("headline", meta["topic"]))
        meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    dtime = int(publish_at.timestamp()) if publish_at else None
    try:
        res = upload(cfg, job_dir / meta["video"], job_dir / meta["cover"], meta["title"], meta["desc"],
                     meta["tags"], dtime, ai_generated=meta.get("ai_generated") is True)
    except Exception:
        history.upsert(job_dir.name, day=meta["day"], topic=meta["topic"], status="upload_failed",
                       path=str(job_dir))
        raise
    pub_date = (publish_at or dt.datetime.now()).date().isoformat()
    history.upsert(job_dir.name, day=meta["day"], topic=meta["topic"], pool_topic=meta.get("pool_topic"),
                   title=meta["title"], path=str(job_dir), bvid=res.get("bvid"), publish_date=pub_date,
                   status="scheduled" if publish_at else "uploaded",
                   uploaded_at=dt.datetime.now().isoformat(timespec="seconds"))
    return {**res, "title": meta["title"]}

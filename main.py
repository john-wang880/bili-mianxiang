"""一日一面相 · 命令行入口

  python main.py check                 检查环境（ffmpeg / 字体 / API Key / biliup / 登录）
  python main.py run                   生成今天这一期（config 里 upload.enabled=true 时自动投稿）
  python main.py run --mock            不调用 GPT，用示例文案离线跑通流程（不会投稿）
  python main.py run --person 曾国藩   临时指定人物（不走队列），可加 --note "重点讲眼神"
  python main.py add 曾国藩 --note "结合冰鉴" --image D:\\图\\曾国藩.jpg   往人物队列里加人
  python main.py topics                查看人物队列
  python main.py batch --days 7        按队列一次生成 7 期，按 publish_time 定时发布到未来 7 天
  python main.py upload output\\xxx    把已生成的某一期投稿（可加 --at "2026-11-27 07:00" 定时）
  python main.py make-character        生成看板娘立绘候选图（kepu 风格用，只需做一次）
"""
import argparse
import datetime as dt
import logging
import shutil
import sys
from pathlib import Path

from facecast.config import env, load_config
from facecast.tts import narration_tempo
from facecast.pipeline import produce, publish
from facecast.topics import History, append_queue, load_queue, pick_next
from facecast.utils import ROOT, ffmpeg_exe, resolve, setup_logging

MOCK_PERSON = "曾国藩"

log = logging.getLogger("facecast")

MIN_LEAD = dt.timedelta(hours=4)   # B站定时发布需要提前一段时间，这里保守取 4 小时
MAX_LEAD = dt.timedelta(days=14)


def _upload_enabled(cfg, args) -> bool:
    if getattr(args, "mock", False) or getattr(args, "no_upload", False):
        return False
    return bool(getattr(args, "upload", False) or cfg["upload"]["enabled"])


def cmd_run(cfg, args) -> None:
    history = History()
    do_upload = _upload_enabled(cfg, args)
    tempo = getattr(args, "narration_tempo", None)
    if tempo is not None:
        cfg = {**cfg, "tts": {**cfg["tts"], "narration_tempo": tempo}}
    today = dt.date.today()
    if do_upload and not args.force:
        done = history.published_on(today)
        if done:
            log.info("今天已经发过了（%s %s），跳过。需要强制再发请加 --force", done.get("title"), done.get("bvid") or "")
            return
    day = history.next_day(int(cfg["channel"]["start_day"]))
    job_dir = None
    # 上次投稿失败的同一期：直接复用，不再重复花 API 费用
    for e in reversed(history.entries):
        if e.get("status") == "upload_failed" and e.get("day") == day and Path(e["path"]).exists() \
                and not args.person and not args.mock and tempo is None:
            job_dir = Path(e["path"])
            log.info("发现上次投稿失败的第 %d 期，复用：%s", day, job_dir)
            break
    if job_dir is None:
        if args.mock:
            person, note = MOCK_PERSON, ""
        elif args.person:
            person, note = args.person, args.note or ""
        else:
            nxt = pick_next(load_queue(), history.used_topics())
            if not nxt:
                log.warning("人物队列已空，今天不发。请在 data/topics.txt 里加人，或运行 python main.py add 人名")
                return
            person, note = nxt["name"], nxt["note"]
        job_dir = produce(cfg, history, day, person, note=note, mock=args.mock)
    if do_upload:
        publish(cfg, history, job_dir)
    else:
        log.info("本次未投稿（upload.enabled=false 或 --no-upload/--mock）。成品在：%s", job_dir)


def _parse_hhmm(s: str) -> dt.time:
    h, m = s.strip().split(":")
    return dt.time(int(h), int(m))


def cmd_batch(cfg, args) -> None:
    history = History()
    do_upload = _upload_enabled(cfg, args)
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    slot_time = _parse_hhmm(cfg["upload"]["publish_time"]).replace(tzinfo=now.tzinfo)
    first = dt.datetime.combine(now.date(), slot_time)
    if first < now + MIN_LEAD:
        first += dt.timedelta(days=1)
    pub_dates = [e.get("publish_date") for e in history.published() if e.get("publish_date")]
    if pub_dates:  # 接在已排期的最后一天后面
        last = dt.date.fromisoformat(max(pub_dates))
        if last >= first.date():
            first = dt.datetime.combine(last + dt.timedelta(days=1), slot_time)
    used = history.used_topics()
    queue = load_queue()
    day0 = history.next_day(int(cfg["channel"]["start_day"]))
    for k in range(args.days):
        when = first + dt.timedelta(days=k)
        if do_upload and when > now + MAX_LEAD:
            log.warning("%s 超出 B站定时发布范围（约 15 天内），停止批量。", when)
            break
        nxt = pick_next(queue, used)
        if not nxt:
            log.warning("人物队列用完了，本次批量只生成了 %d 期。", k)
            break
        used.add(nxt["name"])
        job_dir = produce(cfg, history, day0 + k, nxt["name"], note=nxt["note"], mock=args.mock)
        if do_upload:
            publish(cfg, history, job_dir, publish_at=when)
            log.info("第 %d 期已定时到 %s 发布", day0 + k, when.strftime("%m-%d %H:%M"))


def cmd_upload(cfg, args) -> None:
    job_dir = Path(args.job_dir)
    if not job_dir.is_absolute():
        job_dir = (Path.cwd() / job_dir) if (Path.cwd() / job_dir).exists() else ROOT / job_dir
    at = dt.datetime.strptime(args.at, "%Y-%m-%d %H:%M") if args.at else None
    if at and at < dt.datetime.now() + MIN_LEAD:
        raise SystemExit("定时发布时间至少要在 4 小时以后")
    publish(cfg, History(), job_dir, publish_at=at)


def cmd_make_character(cfg, args) -> None:
    from facecast.image_gen import generate_character

    paths = generate_character(cfg, n=args.n)
    print("候选看板娘已生成：")
    for p in paths:
        print("  ", p)
    print(f"挑一张满意的，复制并改名为 {resolve(cfg['kepu']['character'])} 即可（以后每期都用这张）。")


def cmd_topics(cfg, args) -> None:
    from facecast.image_gen import find_person_image

    used = History().used_topics()
    queue = load_queue()
    left = [q for q in queue if q["name"] not in used]
    print(f"人物队列共 {len(queue)} 人，已发 {len(queue) - len(left)} 人，待发 {len(left)} 人（按顺序）：")
    for q in left:
        img = "有画像" if find_person_image(cfg, q["name"]) else "用看板娘"
        print(f"  - {q['name']}  [{img}]" + (f"  角度：{q['note']}" if q["note"] else ""))
    if not left:
        print("  （空）用 python main.py add 人名 添加，或直接编辑 data/topics.txt")


def cmd_models(cfg, args) -> None:
    """列出接口上可用的模型 ID，用来确认 config.yaml 里的 text_model 写得对不对。"""
    from facecast.llm import get_client

    ids = sorted(m.id for m in get_client().models.list())
    kw = (args.filter or "").lower()
    shown = [i for i in ids if kw in i.lower()] if kw else ids
    print(f"接口上共有 {len(ids)} 个模型" + (f"，包含 '{args.filter}' 的 {len(shown)} 个" if kw else "") + "：")
    for i in shown:
        mark = "  <== 当前 text_model" if i == cfg["openai"]["text_model"] else ""
        print("  ", i, mark)
    if cfg["openai"]["text_model"] not in ids:
        print(f"\n⚠ config.yaml 里的 text_model = {cfg['openai']['text_model']} 不在列表里，请改成上面的某个 ID")


def cmd_add(cfg, args) -> None:
    from facecast.image_gen import IMAGE_EXTS

    name = args.name.strip()
    if name in {q["name"] for q in load_queue()}:
        print(f"{name} 已经在队列里了")
    else:
        append_queue(name, args.note or "")
        print(f"已加入人物队列：{name}" + (f"（{args.note}）" if args.note else ""))
    if args.image:
        src = Path(args.image)
        if not src.exists() or src.suffix.lower() not in IMAGE_EXTS:
            raise SystemExit(f"图片不存在或格式不支持：{src}")
        d = resolve(cfg["kepu"].get("person_image_dir") or "assets/people")
        d.mkdir(parents=True, exist_ok=True)
        for old in d.glob(f"{name}.*"):
            old.unlink()
        dst = d / f"{name}{src.suffix.lower()}"
        shutil.copyfile(src, dst)
        print(f"画像已保存：{dst}")


def cmd_check(cfg, args) -> None:
    ok = lambda b: "OK " if b else "-- "  # noqa: E731
    try:
        ff = ffmpeg_exe(cfg["video"].get("ffmpeg_path", ""))
    except Exception as e:  # noqa: BLE001
        ff = f"未找到（{e}）"
    font = resolve(cfg["video"]["font"])
    key = env("API_KEY") or ""
    u = cfg["upload"]
    print(f"[{ok('未找到' not in ff)}] ffmpeg      {ff}")
    print(f"[{ok(font.exists())}] 字体        {font}")
    print(f"[{ok(bool(key) and '在这里填' not in key)}] API Key     {'已配置' if key and '在这里填' not in key else '未配置（编辑 .env）'}")
    print(f"[{ok(True)}] 接口地址    {env('BASE_URL') or 'OpenAI 官方'}")
    print(f"[{ok(True)}] 模型        文案 {cfg['openai']['text_model']}（{cfg['openai'].get('reasoning_effort') or '默认'}）"
          f" / 配图 {cfg['openai']['image_model']} / 配音 {cfg['tts']['provider']}")
    print(f"[{ok(True)}] 风格        {cfg.get('style')}")
    if cfg.get("style") == "kepu":
        ch = resolve(cfg["kepu"]["character"])
        print(f"[{ok(ch.exists())}] 看板娘      {ch}{'' if ch.exists() else '（未生成：python main.py make-character）'}")
    print(f"[{ok(resolve(u['biliup_path']).exists())}] biliup      {resolve(u['biliup_path'])}")
    print(f"[{ok(resolve(u['cookie_file']).exists())}] B站登录     {resolve(u['cookie_file'])}")
    print(f"[{ok(u['enabled'])}] 自动投稿    {'已开启' if u['enabled'] else '未开启（config.yaml → upload.enabled）'}")
    if fixed := cfg["video"].get("bgm_file"):
        track = resolve(fixed)
        print(f"[{ok(track.is_file())}] 固定配乐    {track}")
    else:
        bgm = resolve(cfg["video"]["bgm_dir"])
        n = sum(p.suffix.lower() in (".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg") for p in bgm.glob("*"))
        print(f"[{ok(n > 0)}] 背景音乐    {n} 首（放在 {bgm}）")
    used = History().used_topics()
    left = [q["name"] for q in load_queue() if q["name"] not in used]
    print(f"[{ok(True)}] 人物队列    待发 {len(left)} 人{'：' + '、'.join(left[:5]) if left else '（日更工作流将自动联网选人）'}")


def main() -> int:
    setup_logging()
    p = argparse.ArgumentParser(description="一日一面相 · B站自动化工作流")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="生成（并投稿）今天这一期")
    r.add_argument("--person", help="临时指定人物（不走队列）")
    r.add_argument("--note", help="配合 --person：本期想重点讲的角度")
    r.add_argument("--narration-tempo", type=narration_tempo, metavar="倍率",
                   help="仅为本次新渲染指定旁白倍率，例如 1.00 或 1.30")
    r.add_argument("--mock", action="store_true", help="不调用 GPT，离线测试")
    r.add_argument("--upload", action="store_true", help="本次强制投稿（忽略 upload.enabled）")
    r.add_argument("--no-upload", action="store_true", help="本次只生成不投稿")
    r.add_argument("--force", action="store_true", help="今天已发过也再发一期")

    b = sub.add_parser("batch", help="批量生成并定时发布")
    b.add_argument("--days", type=int, default=7)
    b.add_argument("--mock", action="store_true")
    b.add_argument("--upload", action="store_true")
    b.add_argument("--no-upload", action="store_true")

    u = sub.add_parser("upload", help="投稿已生成的某一期")
    u.add_argument("job_dir")
    u.add_argument("--at", help='定时发布，格式 "2026-11-27 18:00"')

    a = sub.add_parser("add", help="往人物队列里加人")
    a.add_argument("name", help="人名")
    a.add_argument("--note", help="这期想重点讲的角度")
    a.add_argument("--image", help="这个人的画像/照片，视频和封面会用它代替看板娘")

    c = sub.add_parser("make-character", help="用 GPT 绘图生成看板娘立绘候选图")
    c.add_argument("--n", type=int, default=3, help="生成几张候选")
    m = sub.add_parser("models", help="列出接口上可用的模型 ID")
    m.add_argument("filter", nargs="?", help="只显示包含这个关键词的，比如 6.3")
    sub.add_parser("topics", help="查看人物队列")
    sub.add_parser("check", help="检查运行环境")

    args = p.parse_args()
    cfg = load_config()
    if cfg["video"].get("ffmpeg_path"):
        ffmpeg_exe(cfg["video"]["ffmpeg_path"])
    handlers = {"run": cmd_run, "batch": cmd_batch, "upload": cmd_upload, "topics": cmd_topics,
                "check": cmd_check, "make-character": cmd_make_character, "add": cmd_add, "models": cmd_models}
    try:
        handlers[args.cmd](cfg, args)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception:  # noqa: BLE001
        log.exception("运行失败")
        return 1


if __name__ == "__main__":
    sys.exit(main())

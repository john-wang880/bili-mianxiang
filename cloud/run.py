"""Personal Linux runtime. Nothing in the repository schedules or publishes by itself."""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import logging
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

CODE = Path(__file__).resolve().parents[1]
CN = dt.timezone(dt.timedelta(hours=8))
MARKER = ".facecast-20261213"
SLOTS = (9, 18, 19)


def state_path():
    path = Path(os.environ.get("FACECAST_STATE_DIR", ""))
    if not path.is_absolute():
        raise ValueError("需要绝对路径 FACECAST_STATE_DIR")
    path = path.resolve()
    if path == CODE or CODE in path.parents or path in CODE.parents or path == Path.home().resolve():
        raise ValueError("请使用仓库外的专用私有目录")
    return path


def initialize(root):
    """Explicit, once only. Never recreate a missing production volume on a timer."""
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if any(root.iterdir()):
        raise FileExistsError("初始化只接受空目录，不能覆盖或重置日更历史")
    root.chmod(0o700)
    for source, target in (("data", "data"), ("history-seed", "output"), ("assets", "assets")):
        shutil.copytree(CODE / source, root / target)
    (root / "secrets").mkdir(mode=0o700)
    (root / MARKER).write_text("v1\n", encoding="ascii")


def check_state(root):
    if not (root / MARKER).is_file() or not (root / "data/daily").is_dir():
        raise RuntimeError("状态卷缺失或尚未初始化")
    history = json.loads((root / "data/history.json").read_text(encoding="utf-8"))
    seed = json.loads((CODE / "data/history.json").read_text(encoding="utf-8"))
    def published(rows):
        return {(e["job_id"], e.get("bvid")) for e in rows if e["status"] in ("uploaded", "scheduled")}
    if not published(seed).issubset(published(history)):
        raise RuntimeError("历史回执不完整")
    for path in (root / "data/daily").glob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        folder = record.get("folder")
        if folder and (root / folder).resolve().parent != (root / "output").resolve():
            raise RuntimeError("日更目录不在私有输出区")
        if record.get("phase") == "submitting":
            raise RuntimeError("存在回执不明的投稿，请先在创作中心核实")
    return len(history), len(published(history))


def install_login(root):
    root = root.resolve()
    target = root / "secrets/cookies.json"
    supplied = os.environ.pop("BILI_COOKIES_JSON", "")
    if target.is_symlink() or target.resolve().parent != root / "secrets":
        raise RuntimeError("登录文件路径无效")
    if not target.exists():
        if not supplied or not isinstance(json.loads(supplied), dict):
            raise ValueError("缺少有效的私人登录配置")
        with target.open("x", encoding="utf-8") as handle:
            handle.write(supplied)
    target.chmod(0o600)
    if not json.loads(target.read_text(encoding="utf-8-sig")):
        raise ValueError("登录文件为空")


def check_time(now):
    if now.astimezone(CN).hour not in SLOTS:
        raise ValueError("不在北京时间的备片、复查或投稿时段")


def run(root, mode):
    os.environ["FACECAST_RUNTIME_ROOT"] = str(root)
    os.environ["TZ"] = "Asia/Shanghai"
    if hasattr(time, "tzset"):
        time.tzset()
    os.chdir(root)
    sys.path.insert(0, str(CODE))
    from facecast import daily, utils
    from facecast.config import load_config
    from facecast.fonts import load_font
    from facecast.classic_evidence import REFERENCES
    if utils.ROOT != root or daily.DAILY_DIR != root / "data/daily":
        raise RuntimeError("运行目录不一致")
    cfg = load_config(CODE / "config.yaml")
    cfg["upload"]["enabled"] = False
    total, published = check_state(root)
    load_font(cfg, 48)
    utils.ffmpeg_exe(cfg["video"]["ffmpeg_path"])
    if not REFERENCES or not utils.resolve(cfg["video"]["bgm_file"]).is_file():
        raise RuntimeError("缺少书证或配乐")
    print(f"历史 {total}，已投稿或定时 {published}，书证 {len(REFERENCES)}，旁白 {cfg['tts']['narration_tempo']:.2f}x")
    if mode == "check":
        print("仅离线自检，未调用写稿、配音或投稿服务")
        return
    if mode == "mock":
        from facecast.pipeline import produce
        from facecast.topics import History
        cfg["tts"]["provider"] = "silent"
        cfg["video"].update(width=540, height=960, fps=15)
        cfg["kepu"]["subtitle_size"] = 29
        folder = produce(cfg, History(), 1, "曾国藩", mock=True)
        if not all((folder / f).stat().st_size > 0 for f in ("cover.jpg", "video.mp4", "meta.json")):
            raise RuntimeError("离线渲染缺少产物")
        print("静音模拟渲染完成，禁止投稿")
        return
    if mode != "daily" or os.environ.get("FACECAST_ENABLE_PUBLISH") != "yes":
        raise PermissionError("未启用私有日更")
    now = dt.datetime.now(CN)
    check_time(now)
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("缺少写稿配置")
    cfg["upload"]["biliup_path"] = str(CODE / "tools/biliup/biliup")
    if not Path(cfg["upload"]["biliup_path"]).is_file():
        raise RuntimeError("尚未安装 Linux 投稿工具")
    install_login(root)
    daily.check_ready(cfg)
    cfg["upload"]["enabled"] = True
    daily.run(cfg, now)
    record = daily.read_record(daily.DAILY_DIR / f"{now.date()}.json")
    print("日更阶段", record.get("phase", "请核对历史"), record.get("bvid") or "")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["check", "mock", "init", "daily", "check-state"])
    mode = parser.parse_args().mode
    os.umask(0o077)
    if mode in ("check", "mock"):
        for key in list(os.environ):
            if key.startswith(("OPENAI_", "BILI_", "FACECAST_")):
                del os.environ[key]
        with tempfile.TemporaryDirectory(prefix="facecast-offline-") as folder:
            root = Path(folder).resolve()
            initialize(root)
            with contextlib.chdir(root):
                run(root, mode)
        return
    root = state_path()
    if mode == "init":
        initialize(root)
        print("初始化完毕，未投稿")
    run(root, "daily" if mode == "daily" else "check")


if __name__ == "__main__":
    # Do not include exception text, subprocess output or third-party logs in job logs.
    logging.disable(logging.CRITICAL)
    try:
        main()
    except Exception as exc:
        print("任务停止", type(exc).__name__, "请核对私有状态、依赖与配置，投稿回执不明时勿重试", file=sys.stderr)
        sys.exit(1)


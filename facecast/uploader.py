"""B站投稿：调用开源命令行工具 biliup-rs（https://github.com/biliup/biliup-rs）。

登录：运行 scripts/login_bilibili.ps1，用 B站 App 扫码，cookie 保存在 secrets/cookies.json。
"""
import logging
import re
import subprocess
from pathlib import Path

from .utils import resolve

log = logging.getLogger("facecast")


def clean_tags(tags: list[str], extra: list[str]) -> list[str]:
    out = []
    for raw in list(extra or []) + list(tags or []):
        for t in re.split(r"[,，、]", str(raw)):
            t = re.sub(r"[#\s]", "", t)[:20]
            if t and t not in out:
                out.append(t)
    return out[:10]


def check_ready(cfg: dict) -> tuple[Path, Path]:
    u = cfg["upload"]
    exe, cookie = resolve(u["biliup_path"]), resolve(u["cookie_file"])
    if not exe.exists():
        raise RuntimeError(f"找不到 biliup：{exe}\n请运行 scripts\\get_biliup.ps1 下载，或手动放到该路径")
    if not cookie.exists():
        raise RuntimeError(f"找不到 B站登录信息：{cookie}\n请先运行 scripts\\login_bilibili.ps1 扫码登录")
    return exe, cookie


def renew_login(cfg: dict) -> None:
    """投稿前刷新一下登录信息，避免 cookie 过期（失败不影响投稿）。"""
    u = cfg["upload"]
    exe, cookie = check_ready(cfg)
    cmd = [str(exe)] + (["--proxy", u["proxy"]] if u.get("proxy") else []) + ["-u", str(cookie), "renew"]
    try:
        # 注意：renew 的输出里含有登录凭证，绝不能写进日志
        proc = subprocess.run(cmd, capture_output=True, timeout=90)
        if proc.returncode == 0:
            log.info("已刷新 B站登录")
        else:
            log.warning("刷新 B站登录失败（返回码 %s），继续投稿；如投稿报登录错误请重新扫码", proc.returncode)
    except Exception as e:  # noqa: BLE001
        log.warning("刷新 B站登录失败（继续投稿）：%s", type(e).__name__)


def upload(cfg: dict, video: Path, cover: Path, title: str, desc: str, tags: list[str],
           dtime: int | None = None, *, ai_generated: bool = False) -> dict:
    u = cfg["upload"]
    exe, cookie = check_ready(cfg)
    cmd = [str(exe)]
    if u.get("proxy"):
        cmd += ["--proxy", u["proxy"]]
    cmd += ["-u", str(cookie), "upload",
            "--copyright", str(u.get("copyright", 1)),
            "--tid", str(u["tid"]),
            "--title", title[:80],
            "--desc", desc[:2000],
            "--tag", ",".join(tags),
            "--cover", str(cover)]
    if int(u.get("copyright", 1)) == 2:
        cmd += ["--source", u.get("source") or "网络"]
    if u.get("line"):
        cmd += ["--line", u["line"]]
    if dtime:
        cmd += ["--dtime", str(int(dtime))]
    if ai_generated:
        cmd += ["--submit", "web", "--extra-fields", '{"creation_statement":{"id":1}}']
    cmd.append(str(video))

    renew_login(cfg)
    log.info("开始投稿：%s%s", title, "（定时发布）" if dtime else "")
    proc = subprocess.run(cmd, capture_output=True, timeout=3 * 3600)
    output = (proc.stdout + proc.stderr).decode("utf-8", "replace")
    log_file = video.parent / "upload.log"
    log_file.write_text(output, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"投稿失败（返回码 {proc.returncode}），详见 {log_file}：\n{output[-1500:]}")
    bvid = re.search(r"BV[0-9A-Za-z]{10}", output)
    log.info("投稿成功 %s", bvid.group(0) if bvid else "（未解析到 BV 号，见 upload.log）")
    return {"bvid": bvid.group(0) if bvid else None}

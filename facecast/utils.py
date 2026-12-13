import datetime as _dt
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ["FACECAST_RUNTIME_ROOT"]).resolve() if os.getenv("FACECAST_RUNTIME_ROOT") else Path(__file__).resolve().parent.parent
log = logging.getLogger("facecast")


def setup_logging() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    log_dir = ROOT / "logs"
    log_dir.mkdir(exist_ok=True)
    fmt = "%(asctime)s [%(levelname)s] %(message)s"
    logging.basicConfig(
        level=logging.INFO,
        format=fmt,
        handlers=[
            *([logging.StreamHandler(sys.stdout)] if sys.stdout is not None else []),
            logging.FileHandler(log_dir / f"{_dt.date.today():%Y-%m-%d}.log", encoding="utf-8"),
        ],
        force=True,
    )
    # 第三方库的请求日志太吵
    for name in ("httpx", "httpx2", "httpcore2", "openai", "PIL"):
        logging.getLogger(name).setLevel(logging.WARNING)


def resolve(path: str | Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() else ROOT / p


_FFMPEG: str | None = None


def ffmpeg_exe(configured: str = "") -> str:
    """优先级：配置里的路径 > 系统 PATH > pip 自带的 imageio-ffmpeg。"""
    global _FFMPEG
    if _FFMPEG:
        return _FFMPEG
    if configured and resolve(configured).exists():
        _FFMPEG = str(resolve(configured))
    elif shutil.which("ffmpeg"):
        _FFMPEG = shutil.which("ffmpeg")
    else:
        try:
            import imageio_ffmpeg

            _FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as e:  # pragma: no cover
            raise RuntimeError("找不到 ffmpeg：请运行 scripts/setup.ps1 安装依赖，或在 config.yaml 里填 ffmpeg_path") from e
    return _FFMPEG


def run_ffmpeg(args: list[str], cwd: Path | None = None) -> None:
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *args]
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace")[-3000:]
        raise RuntimeError(f"ffmpeg 执行失败：\n{err}")


def check_media(path: Path, seconds: float, fps: int):
    """完整解码实际视频与混音。时间戳偏差大或任一轨损坏均不进入成片状态。"""
    import os
    import re
    args = [ffmpeg_exe(), "-v", "error", "-nostdin", "-xerror", "-progress", "pipe:2", "-i", str(path),
            "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "null", os.devnull,
            "-map", "0:a:0", "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"]
    # 原始音频走 stdout，避免进度信息和声音混在同一条管道中。
    result = subprocess.run(args, capture_output=True,
                            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    counts = re.findall(rb"(?m)^frame=\s*(\d+)",result.stderr)
    if result.returncode or not counts or abs(int(counts[-1])-round(seconds*fps)) > 1 or abs(len(result.stdout)/16000-seconds) > .10:
        raise RuntimeError("成片解码失败或音画时长与旁白不符，已停止进入投稿阶段。")

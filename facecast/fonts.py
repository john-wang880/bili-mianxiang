from functools import lru_cache

from PIL import ImageFont

from .utils import resolve

FALLBACK_FONTS = [
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
]


@lru_cache(maxsize=64)
def _load(path: str, size: int):
    # Debian fonts-noto-cjk collection: JP, KR, SC, TC, HK.
    return ImageFont.truetype(path, size, index=2 if path.endswith("NotoSansCJK-Bold.ttc") else 0)


def load_font(cfg: dict, size: int):
    candidates = [cfg["video"].get("font")] + FALLBACK_FONTS
    for p in candidates:
        if p and resolve(p).exists():
            return _load(str(resolve(p)), size)
    raise RuntimeError("找不到中文字体，请在 config.yaml 的 video.font 里指定一个 .ttf/.ttc 字体路径")

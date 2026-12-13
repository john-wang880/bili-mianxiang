import copy
import os

import yaml
from dotenv import load_dotenv

from .utils import ROOT

DEFAULTS: dict = {
    "channel": {
        "series_name": "一日一面相",
        "start_day": 1,
        "title_template": "{day}.{series}：{topic}",
    },
    "style": "kepu",
    "kepu": {
        "character": "assets/character.png",
        "use_person_image": True,
        "person_image_dir": "assets/people",
        "crop_face": True,
        "real_image_auto": True,
        "ai_retouch": True,
        "retouch_paintings": False,
        "ai_portrait": False,
        "portrait_style": "traditional Chinese gongbi portrait painting",
        "background": "#000000",
        "image_width_ratio": 1.0,
        "show_book_pages": True,
        "subtitle_size": 58,
        "subtitle_bottom": 0.80,
        "cover_focus": [0.5, 0.33],
        "cover_zoom": 0.85,
        "character_prompt": "original anime-style mascot girl, half-body portrait, clean pure white background",
    },
    "openai": {
        "text_model": "gpt-6.3-astra",
        "reasoning_effort": "xhigh",
        "image_model": "gpt-image-2.6-sunburst",
        "image_quality": "high",
        "generate_images": True,
    },
    "content": {
        "separate_script_review": False,
        "target_seconds": 165,
        "scenes": 4,
        "image_style": "elegant Chinese ink-wash illustration, fictional East Asian person",
        "extra_requirements": "",
    },
    "tts": {
        "provider": "edge",
        "edge_voice": "zh-CN-YunxiNeural",
        "edge_rate": "+8%",
        "narration_tempo": 1.10,
        "openai_model": "gpt-4o-mini-tts",
        "openai_voice": "onyx",
        "openai_instructions": "",
        "gap_seconds": 0.25,
    },
    "video": {
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "ken_burns": True,
        "zoom_ratio": 0.10,
        "bgm_dir": "assets/bgm",
        "bgm_volume": 0.12,
        "font": "C:/Windows/Fonts/msyhbd.ttc",
        "ffmpeg_path": "",
    },
    "upload": {
        "enabled": False,
        "biliup_path": "tools/biliup/biliup.exe",
        "cookie_file": "secrets/cookies.json",
        "tid": 228,
        "copyright": 1,
        "source": "",
        "extra_tags": ["面相", "传统文化"],
        "publish_time": "19:00",
        "line": "",
        "proxy": "",
    },
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path=None) -> dict:
    load_dotenv(ROOT / ".env", override=False)
    path = path or ROOT / "config.yaml"
    with open(path, encoding="utf-8") as f:
        user = yaml.safe_load(f) or {}
    cfg = _merge(DEFAULTS, user)
    if os.name == "posix":
        if cfg["video"]["font"].startswith("C:/Windows/"):
            cfg["video"]["font"] = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
        if cfg["upload"]["biliup_path"] == "tools/biliup/biliup.exe":
            cfg["upload"]["biliup_path"] = "tools/biliup/biliup"
    return cfg


def env(name: str, kind: str | None = None) -> str | None:
    """读取环境变量；kind=IMAGE/TTS 时优先读 OPENAI_IMAGE_xxx 之类的专用配置。"""
    if kind:
        v = os.getenv(f"OPENAI_{kind}_{name}")
        if v:
            return v.strip()
    v = os.getenv(f"OPENAI_{name}")
    return v.strip() if v else None

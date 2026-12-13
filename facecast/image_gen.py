"""配图：调用 GPT 绘图接口；失败或关闭时用内置的水墨风文字卡片兜底。"""
import base64
import logging
import math
import shutil
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from .fonts import load_font
from .llm import get_client
from .utils import resolve

log = logging.getLogger("facecast")


def _api_size(model: str, w: int, h: int) -> str:
    portrait, landscape = h > w * 1.1, w > h * 1.1
    if model.startswith("dall-e"):
        return "1024x1792" if portrait else "1792x1024" if landscape else "1024x1024"
    return "1024x1536" if portrait else "1536x1024" if landscape else "1024x1024"


def _generate_one(cfg: dict, prompt: str, out: Path, square: bool = False) -> None:
    o, v = cfg["openai"], cfg["video"]
    model = o["image_model"]
    size = "1024x1024" if square else _api_size(model, v["width"], v["height"])
    kwargs = {"model": model, "prompt": prompt, "n": 1, "size": size}
    if model.startswith("dall-e"):
        kwargs["response_format"] = "b64_json"
        kwargs["quality"] = "hd" if o.get("image_quality") == "high" else "standard"
    elif o.get("image_quality"):
        kwargs["quality"] = o["image_quality"]
    client = get_client("IMAGE")
    try:
        resp = client.images.generate(**kwargs)
    except Exception as e:  # noqa: BLE001
        # 新模型参数不兼容时（如 quality / size），去掉这些参数再试一次
        if "quality" in str(e) or "size" in str(e):
            log.warning("绘图参数不兼容（%s），去掉 quality/size 重试", e)
            kwargs.pop("quality", None)
            kwargs.pop("size", None)
            resp = client.images.generate(**kwargs)
        else:
            raise
    d = resp.data[0]
    if getattr(d, "b64_json", None):
        out.write_bytes(base64.b64decode(d.b64_json))
    elif getattr(d, "url", None):
        req = urllib.request.Request(d.url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            out.write_bytes(r.read())
    else:
        raise RuntimeError("绘图接口没有返回图片数据")
    Image.open(out).verify()


def fallback_card(cfg: dict, text: str, index: int, out: Path, square: bool = False) -> None:
    """不调用绘图接口时的兜底画面：宣纸底色 + 淡墨圆 + 大字。"""
    w = 1024
    h = w if square else int(w * cfg["video"]["height"] / cfg["video"]["width"])
    top, bottom = (236, 224, 200), (196, 170, 132)
    strip = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / (h - 1)
        strip.putpixel((0, y), tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3)))
    img = strip.resize((w, h))
    ink = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(ink)
    r = int(w * 0.36)
    cx, cy = w // 2, int(h * 0.42)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=70)
    for k in range(6):  # 几笔淡墨
        a = (index * 1.3 + k) * math.pi / 3.2
        x0, y0 = cx + int(r * 1.3 * math.cos(a)), cy + int(r * 1.3 * math.sin(a))
        d.line([x0, y0, cx + (cx - x0) // 3, cy + (cy - y0) // 3], fill=40, width=18)
    ink = ink.filter(ImageFilter.GaussianBlur(28))
    img.paste((40, 30, 22), mask=ink)
    draw = ImageDraw.Draw(img)
    big = load_font(cfg, int(w * 0.42))
    draw.text((cx, cy), "相", font=big, fill=(245, 238, 222), anchor="mm")
    small = load_font(cfg, int(w * 0.075))
    draw.text((cx, int(h * 0.72)), text[:12], font=small, fill=(60, 40, 28), anchor="mm")
    img.save(out)


def generate_character(cfg: dict, n: int = 3) -> list[Path]:
    """生成 n 张看板娘候选图到 assets/character_candidates/，挑一张满意的改名为 assets/character.png。"""
    out_dir = resolve("assets/character_candidates")
    out_dir.mkdir(parents=True, exist_ok=True)
    prompt = cfg["kepu"]["character_prompt"].strip() + ". Single character, centered, no text, no watermark."
    paths = []
    start = len(list(out_dir.glob("char_*.png")))
    for i in range(n):
        p = out_dir / f"char_{start + i + 1}.png"
        _generate_one(cfg, prompt, p, square=True)
        log.info("看板娘候选图已生成：%s", p)
        paths.append(p)
    target = resolve(cfg["kepu"]["character"])
    if paths and not target.exists():
        shutil.copyfile(paths[0], target)
        log.info("已把第一张设为默认看板娘：%s（不满意可以换成其他候选图）", target)
    return paths


IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")


def find_person_image(cfg: dict, name: str) -> Path | None:
    """assets/people/ 下和人名同名的图片（你自己放的画像/照片）。"""
    d = resolve(cfg["kepu"].get("person_image_dir") or "assets/people")
    for ext in IMAGE_EXTS:
        p = d / f"{name}{ext}"
        if p.exists():
            return p
    return None


def ensure_character(cfg: dict, allow_api: bool) -> Path:
    """kepu 风格需要一张固定立绘；没有的话自动生成（或用占位图先跑通流程）。"""
    target = resolve(cfg["kepu"]["character"])
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    if allow_api and cfg["openai"].get("generate_images", True):
        try:
            generate_character(cfg, n=1)
            if target.exists():
                return target
        except Exception as e:  # noqa: BLE001
            log.warning("看板娘生成失败，先用占位图：%s", e)
    placeholder = resolve("assets/character_placeholder.png")
    if not placeholder.exists():
        fallback_card(cfg, "看板娘待定", 0, placeholder, square=True)
    log.warning("未找到看板娘立绘 %s，本次使用占位图。运行 python main.py make-character 生成", target)
    return placeholder


def generate_images(cfg: dict, script: dict, job_dir: Path) -> list[Path]:
    style = cfg["content"]["image_style"].strip()
    use_api = cfg["openai"].get("generate_images", True)
    paths = []
    for i, scene in enumerate(script["scenes"], 1):
        out = job_dir / f"scene_{i}.png"
        paths.append(out)
        if out.exists():
            continue  # 断点续跑：已经生成过就不再花钱
        if use_api:
            prompt = (f"{scene['image_prompt']}. Style: {style}. "
                      "No text, no letters, no captions, no watermark, not a real celebrity.")
            try:
                _generate_one(cfg, prompt, out)
                log.info("配图 %d/%d 完成", i, len(script["scenes"]))
                continue
            except Exception as e:  # noqa: BLE001
                log.warning("配图 %d 生成失败，改用兜底卡片：%s", i, e)
                out.unlink(missing_ok=True)
        fallback_card(cfg, script["topic"], i, out)
    return paths

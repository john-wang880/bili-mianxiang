"""人物画像：上传图自动人脸裁剪 + 高清放大；没有上传图时用最新绘图模型画一张古风画像。"""
import logging
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

log = logging.getLogger("facecast")

TARGET = 1080  # 输出边长（视频宽度）


def _haar_faces(img: Image.Image) -> list[tuple[int, int, int, int]]:
    try:
        import cv2
        import numpy as np
    except Exception:  # noqa: BLE001
        return []
    gray = cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2GRAY)
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    min_side = max(40, int(min(img.size) * 0.06))
    faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(min_side, min_side))
    return [tuple(int(v) for v in f) for f in faces]


def _detect_face(img: Image.Image, hint: tuple[int, int, int, int] | None = None):
    """返回人脸框 (x, y, w, h)。有 hint（GPT 视觉定位的框）时，优先取与之重叠的 Haar 框做精修，否则直接用 hint。"""
    faces = _haar_faces(img)
    if hint:
        hx, hy, hw, hh = hint
        hcx, hcy = hx + hw / 2, hy + hh / 2
        near = [f for f in faces if abs(f[0] + f[2] / 2 - hcx) < max(hw, f[2]) * 0.6
                and abs(f[1] + f[3] / 2 - hcy) < max(hh, f[3]) * 0.6]
        return max(near, key=lambda f: f[2] * f[3]) if near else hint
    if not faces:
        return None
    return max(faces, key=lambda f: f[2] * f[3])


def analyze_image(cfg: dict, src: Path, name: str) -> dict | None:
    """用 GPT 视觉：找出「name」本人的脸（多人画像也能分清主角），并判断是照片还是绘画。
    返回 {"face": (x, y, w, h) 像素坐标或 None, "kind": "photo"/"painting"}。"""
    import base64
    import io
    import json
    import re

    from .llm import get_client

    with Image.open(src) as im:
        img = ImageOps.exif_transpose(im).convert("RGB")
    W, H = img.size
    small = img.copy()
    small.thumbnail((1024, 1024))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=88)
    data_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    prompt = (f"这是一张「{name}」的画像或照片。请找出{name}本人的脸（画中有多人时，取主角：通常是最大、"
              "最居中或衣冠最尊贵的那位），并判断这张图是照片还是绘画。"
              '另列2至4处清楚可见、各自不同的面部细节，写明位置、轮廓及一处表情或视角的反差。看不清就少列，'
              '不将眼镜、衣物、道具当作面部特征。不评价真人性格、命运、能力、经历或健康。'
              '只输出 JSON：{"details": ["具体观察"], "face": [x0, y0, x1, y1], "kind": "photo" 或 "painting"}，'
              "坐标按图片宽高归一化到 0~1000；找不到脸时 face 为 null。")
    kwargs = {"model": cfg["openai"]["text_model"],
              "messages": [{"role": "user", "content": [
                  {"type": "text", "text": prompt},
                  {"type": "image_url", "image_url": {"url": data_url}}]}]}
    try:
        resp = get_client().chat.completions.create(**kwargs, reasoning_effort="low")
    except Exception as e:  # noqa: BLE001
        if "reasoning" not in str(e):
            raise
        resp = get_client().chat.completions.create(**kwargs)
    text = resp.choices[0].message.content or ""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    data = json.loads(m.group(0))
    face = data.get("face")
    box = None
    if isinstance(face, list) and len(face) == 4:
        x0, y0, x1, y1 = [float(v) / 1000 for v in face]
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        if x1 - x0 > 0.01 and y1 - y0 > 0.01:
            box = (int(x0 * W), int(y0 * H), int((x1 - x0) * W), int((y1 - y0) * H))
    details = data.get("details")
    observations = [v.strip()[:100] for v in details if isinstance(v,str) and v.strip()] if isinstance(details,list) else []
    return {"details": observations[:4], "face": box, "kind": "painting" if data.get("kind") == "painting" else "photo"}


def _to_hd(img: Image.Image) -> Image.Image:
    """缩放到 1080x1080；放大时用 LANCZOS + 轻微锐化，让小图也看着清楚。"""
    upscale = img.width < TARGET
    img = img.resize((TARGET, TARGET), Image.LANCZOS)
    if upscale:
        img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=70, threshold=3))
    return img


def prepare_portrait(src: Path, out: Path, crop_face: bool = True,
                     hint: tuple[int, int, int, int] | None = None) -> Path:
    """把任意比例的画像/照片处理成 1080 的正方形：以人脸为中心裁出头肩，再高清化。"""
    with Image.open(src) as im:
        img = ImageOps.exif_transpose(im).convert("RGB")
    W, H = img.size
    side = min(W, H)
    face = _detect_face(img, hint) if crop_face else None
    if face:
        x, y, w, h = face
        side = min(int(max(w, h) * 2.35), W, H)  # 留出头发和肩膀
        cx, cy = x + w / 2, y + h * 0.62
        log.info("检测到人脸，按人脸居中裁剪")
    else:
        cx, cy = W / 2, (side / 2 if H > W else H / 2)  # 竖图没检测到脸：取上半部分
    x0 = int(min(max(cx - side / 2, 0), W - side))
    y0 = int(min(max(cy - side / 2, 0), H - side))
    img = _to_hd(img.crop((x0, y0, x0 + side, y0 + side)))
    img.save(out)
    return out


RETOUCH_PROMPT = (
    "Restore and enhance this real photograph / historical portrait for a high-definition video: "
    "remove dust, scratches, stains, noise and compression artifacts, improve sharpness, clarity and "
    "natural color balance. Keep it the exact same real person: identical facial features, face shape, "
    "eyes, brows, nose, mouth, ears, wrinkles, moles, beard, expression, pose, clothing and composition. "
    "Do not beautify, do not change age, do not add or remove anything, do not change the art style."
)


def ai_retouch(cfg: dict, src: Path, out: Path) -> Path:
    """用 image_model 的图片编辑接口做轻度修图（修复/去噪/提清晰度），要求五官完全不变。"""
    import base64

    from .llm import get_client

    client = get_client("IMAGE")
    kwargs = {"model": cfg["openai"]["image_model"], "prompt": RETOUCH_PROMPT, "size": "1024x1024",
              "input_fidelity": "high", "quality": cfg["openai"].get("image_quality") or "high"}
    for attempt in range(3):
        try:
            with open(src, "rb") as f:
                resp = client.images.edit(image=f, **kwargs)
            break
        except Exception as e:  # noqa: BLE001
            dropped = [k for k in ("input_fidelity", "quality", "size") if k in kwargs and k in str(e)]
            if not dropped or attempt == 2:
                raise
            log.warning("修图参数不兼容，去掉 %s 重试", dropped)
            for k in dropped:
                kwargs.pop(k)
    out.write_bytes(base64.b64decode(resp.data[0].b64_json))
    return out


def generate_ai_portrait(cfg: dict, script: dict, out: Path) -> Path:
    """用 GPT 绘图模型按史料相貌画一张古风半身像（工笔/肖像画风格，不做写实照片）。"""
    from .image_gen import _generate_one

    desc = (script.get("portrait_prompt") or f"portrait of {script['topic']}").strip()
    style = cfg["kepu"].get("portrait_style") or "traditional Chinese gongbi portrait painting"
    prompt = (f"{desc}. Head-and-shoulders portrait, facing the viewer, the face is large, sharp and centered "
              f"with every facial feature clearly visible, plain light background. Style: {style}. "
              f"No text, no seal, no watermark.")
    _generate_one(cfg, prompt, out, square=True)
    return out

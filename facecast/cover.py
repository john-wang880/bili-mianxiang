"""B站封面：16:9，模糊背景 + 清晰配图 + 大字标题。"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .fonts import load_font


def make_cover_kepu(cfg: dict, character: Path, text: str, out: Path) -> Path:
    """仿「一日一科普」封面：看板娘脸部特写 + 底部居中白色粗描边大字关键词。"""
    W, H = 1920, 1080
    k = cfg["kepu"]
    with Image.open(character) as im:
        rgba = im.convert("RGBA")
    src = Image.new("RGB", rgba.size, (255, 255, 255))
    src.paste(rgba, (0, 0), rgba)
    iw, ih = src.size
    cw = iw * min(1.0, float(k.get("cover_zoom", 0.85)))
    ch = cw * H / W
    if ch > ih:
        ch, cw = ih, ih * W / H
    fx, fy = (k.get("cover_focus") or [0.5, 0.33])[:2]
    cx = min(max(iw * fx, cw / 2), iw - cw / 2)
    cy = min(max(ih * fy, ch / 2), ih - ch / 2)
    box = (int(cx - cw / 2), int(cy - ch / 2), int(cx + cw / 2), int(cy + ch / 2))
    img = src.crop(box).resize((W, H), Image.LANCZOS)

    d = ImageDraw.Draw(img)
    text = text.replace("|", "").replace("｜", "").strip()
    size = 210
    while size > 80 and load_font(cfg, size).getlength(text) > W * 0.88:
        size -= 6
    f = load_font(cfg, size)
    d.text((W // 2, H - 70), text, font=f, fill=(255, 255, 255), anchor="md",
           stroke_width=max(8, size // 14), stroke_fill=(0, 0, 0))
    img.save(out, quality=92)
    return out


def make_cover(cfg: dict, image: Path, cover_text: str, day: int, out: Path) -> Path:
    W, H = 1920, 1080
    with Image.open(image) as im:
        src = im.convert("RGB")
    bg = ImageOps.fit(src, (W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(28))
    bg = Image.blend(bg, Image.new("RGB", (W, H), (12, 8, 6)), 0.5)

    # 右侧清晰配图
    fg_h = H - 120
    fg_w = min(int(src.width * fg_h / src.height), int(W * 0.48))
    fg = ImageOps.fit(src, (fg_w, fg_h), Image.LANCZOS)
    fx, fy = W - fg_w - 60, 60
    frame = Image.new("RGB", (fg_w + 12, fg_h + 12), (236, 200, 126))
    bg.paste(frame, (fx - 6, fy - 6))
    bg.paste(fg, (fx, fy))

    d = ImageDraw.Draw(bg)
    left, right = 90, fx - 70
    max_w = right - left

    # 系列徽标
    badge = f"{cfg['channel']['series_name']} · 第{day}期"
    bf = load_font(cfg, 58)
    bw = int(bf.getlength(badge))
    d.rounded_rectangle([left, 110, left + bw + 60, 110 + 96], radius=22, fill=(236, 200, 126))
    d.text((left + 30, 110 + 48), badge, font=bf, fill=(40, 24, 12), anchor="lm")

    # 大字
    lines = [s.strip() for s in cover_text.replace("｜", "|").split("|") if s.strip()][:3] or [cover_text]
    size = 190
    while size > 60:
        f = load_font(cfg, size)
        if all(f.getlength(s) <= max_w for s in lines):
            break
        size -= 6
    f = load_font(cfg, size)
    line_h = int(size * 1.22)
    y = int((H - line_h * len(lines)) / 2) + 70
    colors = [(255, 255, 255), (255, 214, 102), (255, 255, 255)]
    for i, s in enumerate(lines):
        d.text((left, y), s, font=f, fill=colors[i % 3], stroke_width=8, stroke_fill=(0, 0, 0))
        y += line_h
    d.text((left, H - 90), "AI辅助创作", font=load_font(cfg, 34), fill=(220, 210, 190))
    bg.save(out, quality=92)
    return out

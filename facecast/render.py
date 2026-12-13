"""视频合成：画面推拉 + 片头信息条 + 逐句字幕 + 配音 + 背景音乐。全部用 ffmpeg 完成。"""
import logging
import random
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .fonts import load_font
from .tts import concat_wavs
from .utils import resolve, run_ffmpeg

log = logging.getLogger("facecast")

NO_LEAD = set("，。、；：！？,.;:!?）」』》】…")
STRIP_TAIL = "，。、；,.;"


def _scale(cfg: dict) -> float:
    return min(cfg["video"]["width"], cfg["video"]["height"]) / 1080


def _portrait(cfg: dict) -> bool:
    return cfg["video"]["height"] > cfg["video"]["width"]


def _greedy_wrap(text: str, font, max_width: float) -> list[str]:
    lines, cur = [], ""
    for ch in text:
        if cur and font.getlength(cur + ch) > max_width and ch not in NO_LEAD:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def wrap_text(text: str, font, max_width: float) -> list[str]:
    """折行并尽量让每行一样长，避免第二行只剩一两个字。"""
    lines = _greedy_wrap(text, font, max_width)
    if len(lines) < 2:
        return lines
    target = font.getlength(text) / len(lines) + font.size * 0.6
    balanced = _greedy_wrap(text, font, min(max_width, target))
    return balanced if len(balanced) == len(lines) else lines


def _fit_font(cfg, text: str, size: int, max_width: float, min_size: int = 20):
    while size > min_size:
        f = load_font(cfg, size)
        if f.getlength(text) <= max_width:
            return f
        size -= 2
    return load_font(cfg, min_size)


def prepare_background(cfg: dict, src: Path, out: Path) -> None:
    """把配图裁成视频比例；开启推拉时放大 2 倍，避免 zoompan 抖动。"""
    v = cfg["video"]
    k = 2 if v.get("ken_burns", True) else 1
    with Image.open(src) as im:
        im = ImageOps.fit(im.convert("RGB"), (v["width"] * k, v["height"] * k), Image.LANCZOS)
        im.save(out)


def _vertical_gradient(w: int, h: int, a0: int, a1: int) -> Image.Image:
    strip = Image.new("L", (1, h))
    for y in range(h):
        strip.putpixel((0, y), int(a0 + (a1 - a0) * y / max(1, h - 1)))
    return strip.resize((w, h))


def render_header(cfg: dict, day: int, topic: str, out: Path) -> None:
    v = cfg["video"]
    W, H, s = v["width"], v["height"], _scale(cfg)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    top_h = int(H * (0.2 if _portrait(cfg) else 0.24))
    bot_h = int(H * (0.38 if _portrait(cfg) else 0.32))
    black = Image.new("RGBA", (W, top_h), (0, 0, 0, 255))
    shade.paste(black, (0, 0), _vertical_gradient(W, top_h, 185, 0))
    black = Image.new("RGBA", (W, bot_h), (0, 0, 0, 255))
    shade.paste(black, (0, H - bot_h), _vertical_gradient(W, bot_h, 0, 215))
    img = Image.alpha_composite(img, shade)

    d = ImageDraw.Draw(img)
    pad = int(56 * s)
    y0 = int(H * (0.045 if _portrait(cfg) else 0.06))
    series = cfg["channel"]["series_name"]
    f_series = load_font(cfg, int(50 * s))
    d.text((pad, y0), series, font=f_series, fill=(236, 200, 126, 255))
    line2 = f"第{day}期 · {topic}"
    f_topic = _fit_font(cfg, line2, int(70 * s), W - 2 * pad)
    d.text((pad, y0 + int(72 * s)), line2, font=f_topic, fill=(255, 255, 255, 255),
           stroke_width=max(2, int(3 * s)), stroke_fill=(0, 0, 0, 200))
    f_mark = load_font(cfg, int(28 * s))
    d.text((W - pad, y0 + int(10 * s)), "AI生成", font=f_mark, fill=(255, 255, 255, 170), anchor="ra")
    img.save(out)


def render_subtitle(cfg: dict, text: str, out: Path, size: int | None = None,
                    bottom_ratio: float | None = None, stroke: int | None = None) -> None:
    v = cfg["video"]
    W, H, s = v["width"], v["height"], _scale(cfg)
    text = text.strip().rstrip(STRIP_TAIL)
    size = size or int((68 if _portrait(cfg) else 60) * s)
    font = load_font(cfg, size)
    lines = wrap_text(text, font, W * 0.86)
    if len(lines) > 3:  # 太长就缩小字号
        font = load_font(cfg, int(size * 0.8))
        lines = wrap_text(text, font, W * 0.88)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    line_h = int(font.size * 1.32)
    bottom = int(H * (bottom_ratio or (0.80 if _portrait(cfg) else 0.92)))
    y = bottom - line_h * len(lines)
    sw = stroke if stroke is not None else max(3, int(6 * s))
    for ln in lines:
        d.text((W // 2, y), ln, font=font, fill=(255, 255, 255, 255), anchor="ma",
               stroke_width=sw, stroke_fill=(0, 0, 0, 255))
        y += line_h
    img.save(out)


# ---------------- kepu 风格（仿「一日一科普」） ----------------
def _hex_rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) if len(c) == 6 else (0, 0, 0)


def compose_kepu_frame(cfg: dict, character: Path, out: Path) -> None:
    """人物照片按画幅等比取景；栏目立绘、文字卡沿用居中排版。"""
    v, k = cfg["video"], cfg["kepu"]
    W, H = v["width"], v["height"]
    canvas = Image.new("RGB", (W, H), _hex_rgb(k.get("background", "#000000")))
    with Image.open(character) as im:
        im = im.convert("RGBA")
    if character.name == "portrait.png" and k.get("photo_layout", "center") == "fill":
        from .portrait import _detect_face

        photo = im.convert("RGB")
        face = _detect_face(photo)
        scale = max(W / photo.width, H / photo.height)
        cw, ch = W / scale, H / scale
        if face:
            x, y, fw, fh = face
        # 为发际线、耳朵和下巴留空间。若近景过紧，以原照片柔焦铺底。
        if face and fw * 1.18 <= cw and fh * 1.32 <= ch:
            left = min(max(x + fw / 2 - cw / 2, 0), photo.width - cw)
            top = min(max(y + fh * 0.47 - ch * 0.43, 0), photo.height - ch)
            canvas = photo.resize((W, H), Image.LANCZOS, box=(left, top, left + cw, top + ch))
        elif photo.size == (W, H):
            canvas = photo
        else:
            canvas = ImageOps.fit(photo, (W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(max(1, min(W, H) / 22)))
            canvas = Image.blend(canvas, Image.new("RGB", (W, H), "black"), 0.24)
            inner = ImageOps.contain(photo, (W, H), Image.LANCZOS)
            canvas.paste(inner, ((W - inner.width) // 2, (H - inner.height) // 2))
        canvas.save(out)
        return
    w = int(W * float(k.get("image_width_ratio", 1.0)))
    h = int(im.height * w / im.width)
    if h > H * 0.8:
        h = int(H * 0.8)
        w = int(im.width * h / im.height)
    im = im.resize((w, h), Image.LANCZOS)
    canvas.paste(im, ((W - w) // 2, (H - h) // 2), im)
    canvas.save(out)


def render_ai_mark(cfg: dict, out: Path) -> None:
    """按《人工智能生成合成内容标识办法》在画面角落加一个小的显式标识。"""
    v = cfg["video"]
    W, H, s = v["width"], v["height"], _scale(cfg)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f = load_font(cfg, int(26 * s))
    d.text((int(36 * s), int(H * 0.04)), "AI生成", font=f, fill=(255, 255, 255, 150))
    img.save(out)


_YEAR = r"(?:约)?(?:公元前)?[0-9〇零一二三四五六七八九]{1,4}"
_IDENTITY_YEARS = re.compile(rf"(?<=[，（])({_YEAR})年(?:—|至)(?:({_YEAR})年|至?今)(?=）?。?$)")
_YEAR_DIGITS = str.maketrans("〇零一二三四五六七八九", "00123456789")


def _identity_caption(line: str) -> str:
    """仅排版片头的确切年份，保留原姓名、断句及史料中的限定词。"""
    span = _IDENTITY_YEARS.search(line)
    if not span:
        return line
    years = f"{span[1]}-{span[2] or '今'}".translate(_YEAR_DIGITS)
    return line[:span.start()] + years + line[span.end():]


# 对应已校读的扫描文件，只截取图或位置说明。排除旁侧断语。
_EXCERPTS = {
    "ma1-5": (135, 18, 495, 375), "ma1-60": (16, 156, 538, 384),
    "ma1-87": (43, 107, 551, 345), "quan-66": (1, 195, 316, 670),
    "quan-67": (445, 2, 581, 323), "shui1-17": (217, 5, 572, 721),
    "shui1-40": (75, 2, 410, 620),
    "shui1-56": (562, 425, 624, 779),
}


def _page_plate(cfg, scan):
    from .classic_evidence import REFERENCE_DIR, REFERENCES
    book = next(item["book"] for item in REFERENCES.values() if scan in item["scans"])
    w, h = cfg["video"]["width"], cfg["video"]["height"]
    scale = _scale(cfg)
    plate = Image.new("RGBA", (w, h), "#152923")
    d = ImageDraw.Draw(plate)
    d.text((w//2, int(h*.124)), f"《{book}》", anchor="mm",
           font=load_font(cfg, int(62*scale)), fill="#fff7e3")
    with Image.open(REFERENCE_DIR / "书页" / (scan + ".png")) as page:
        excerpt = page.crop(_EXCERPTS[scan]).convert("RGB")
    excerpt = ImageOps.contain(excerpt, (int(w*.81), int(h*.415)), Image.LANCZOS)
    x, y = (w-excerpt.width)//2, int(h*.377)-excerpt.height//2
    pad = int(24*scale)
    d.rectangle((x-pad, y-pad, x+excerpt.width+pad, y+excerpt.height+pad), fill="white")
    plate.paste(excerpt, (x,y))
    d.text((w//2, int(h*.64)), f"上海文明书局本  ·  扫描第 {scan.split('-')[-1]} 页（局部）",
           anchor="mm", font=load_font(cfg, int(37*scale)), fill="#e6d1a6")
    return plate


def _cue_plan(script, audio, with_pages):
    from .classic_evidence import REFERENCES
    from .captions import Cue, timed_parts
    tracks = iter(audio)
    t = 0.
    cues = []
    shown = set()
    for scene in script["scenes"]:
        section = scene.get("section", "")
        # 只在真正念到该段书证时插入原页，不把书页盖到后面的看图句上。
        basis = scene.get("book_basis", "")
        scan = ""
        ref = REFERENCES.get(scene.get("classic_source"))
        pos = "".join(scene["lines"]).find(basis)
        if with_pages and section == "portrait" and ref and basis and pos >= 0 and len(shown) < 2:
            candidate = ref["scans"][-1]
            if candidate not in shown and candidate in _EXCERPTS and any(term in basis for term in ref["terms"]):
                scan = candidate
        offset = 0
        page_start = None
        for line in scene["lines"]:
            path, dur = next(tracks)
            identity = not cues and section in ("identity", "")
            text = _identity_caption(line) if identity else line
            for a,b,part in timed_parts(text, path, dur, identity=identity):
                use = ""
                if (scan and offset < pos + len(basis) and offset + len(part) > pos and
                        (page_start is None or t+b-page_start <= 7.2)):
                    if page_start is None:
                        page_start = t+a
                    shown.add(scan)
                    use = scan
                cues.append(Cue(t+a, t+b, part, section, use))
                offset += len(part)
            t += dur
    if not cues or next(tracks, None) is not None:
        raise ValueError("配音与字幕段落不一致")
    return cues


def _caption_rows(text, cfg):
    from .captions import break_costs
    w = cfg["video"]["width"]
    size = round(cfg["kepu"].get("subtitle_size", 58) * _scale(cfg))
    font = load_font(cfg, size)
    if font.getlength(text) <= .865*w:
        return font, [text]
    costs = break_costs(text)
    candidates = []
    for i in range(1,len(text)):
        left, right = text[:i], text[i:]
        a, b = font.getlength(left), font.getlength(right)
        joiner = -25 if len(text) > 18 and left.endswith("，") else 0
        candidates.append((joiner + costs[i] + abs(a-b)/font.size*1.5 + max(0,max(a,b)-.86*w)*.5, i))
    if not candidates:
        return font,[text]
    i = min(candidates)[1]
    rows = [text[:i].rstrip("，,"), text[i:]]
    font = _fit_font(cfg, max(rows, key=font.getlength), size, .87*w, max(10,int(20*_scale(cfg))))
    return font, rows


def render_video_kepu(cfg: dict, job_dir: Path, script: dict, character: Path,
                      audio: list[tuple[Path, float]]) -> Path:
    import json
    from dataclasses import asdict
    from statistics import median
    k, v = cfg["kepu"], cfg["video"]
    work = job_dir / "render"
    work.mkdir(exist_ok=True)
    base, mark = work / "base.png", work / "mark.png"
    compose_kepu_frame(cfg, character, base)
    render_ai_mark(cfg, mark)
    cues = _cue_plan(script, audio, k.get("show_book_pages", True))
    w, h, fps = v["width"], v["height"], int(v["fps"])
    timeline, frames, plates = [], ["ffconcat version 1.0"], {}
    with Image.open(mark) as img:
        badge = img.convert("RGBA")
    legacy = script["scenes"][0].get("section") == "portrait"
    for i, cue in enumerate(cues):
        if cue.scan and cue.scan not in plates:
            plates[cue.scan] = _page_plate(cfg, cue.scan)
        overlay = plates[cue.scan].copy() if cue.scan else Image.new("RGBA", (w,h))
        overlay.alpha_composite(badge)
        draw = ImageDraw.Draw(overlay)
        if legacy and not i:
            identity = next((s["lines"][0] for s in script["scenes"] if s["section"] == "identity"), "")
            identity = _identity_caption(identity).rstrip("。")
            f = _fit_font(cfg, identity, round(40 * _scale(cfg)), w*.85)
            draw.text((w//2,h*.1),identity,font=f,fill="white",anchor="ma",stroke_width=2,stroke_fill="black")
        text = cue.text.strip().rstrip(STRIP_TAIL + "：")
        font, rows = _caption_rows(text, cfg)
        bottom = int(h * float(k.get("subtitle_bottom", .80)))
        step = round(font.size * 1.36)
        for j,row in enumerate(rows):
            draw.text((w//2, bottom-step*(len(rows)-1-j)),row,anchor="md",font=font,
                      stroke_width=max(2,round(4*_scale(cfg))),fill="white",stroke_fill="black")
        name = f"sub_{i:03d}.png"
        overlay.save(work/name, compress_level=2)
        a,b = round(cue.start*fps),round(cue.end*fps)
        if b <= a:
            raise ValueError("字幕时长不足一帧")
        frames.extend([f"file '{name}'",f"option framerate {fps}",f"duration {(b-a)/fps:.9f}"])
        timeline.append({**asdict(cue), "start":a/fps, "end":b/fps,"rows":rows})
    # 重复末帧作 concat 的结束时间标记；用累计帧号取整，长片不漂移。
    frames.extend([f"file '{name}'",f"option framerate {fps}"])
    (work/"cues.ffconcat").write_text("\n".join(frames)+"\n",encoding="ascii")
    (work/"captions.json").write_text(json.dumps(timeline,ensure_ascii=False,indent=2),encoding="utf8")
    silent_video = work / "video_noaudio.mp4"
    run_ffmpeg(["-i",base.name, "-f","concat","-safe","0","-i","cues.ffconcat",
                "-filter_complex",f"[0:v]loop=loop=-1:size=1:start=0,setpts=N/({fps}*TB),fps={fps}[bg];"
                f"[1:v]fps={fps},format=rgba[sub];[bg][sub]overlay=shortest=1,format=yuv420p[v]",
                "-map","[v]","-frames:v",str(b),"-c:v","libx264","-preset","veryfast","-crf","20",
                silent_video.name],cwd=work)
    out = job_dir / "video.mp4"
    _mux_audio(cfg, work, silent_video, audio, out)
    # 解码整片，实际流长度与合成时间都要一致。
    from .utils import check_media
    check_media(out, cues[-1].end, fps)
    log.info("短字幕 %d 屏，中位 %.2f 秒，书影 %d 页",len(cues),median(c.end-c.start for c in cues),len(plates))
    return out



def _render_scene(cfg: dict, bg: Path, header: Path, subs: list[tuple[Path, float, float]],
                  duration: float, index: int, out: Path) -> None:
    v = cfg["video"]
    W, H, fps = v["width"], v["height"], int(v["fps"])
    frames = max(1, round(duration * fps))
    zr = float(v.get("zoom_ratio", 0.1)) if v.get("ken_burns", True) else 0.0
    if zr == 0:
        z = "1"
    elif index % 2 == 0:
        z = f"1+{zr}*on/{frames}"            # 慢慢推近
    else:
        z = f"{1 + zr}-{zr}*on/{frames}"      # 慢慢拉远
    inputs = ["-i", str(bg), "-i", str(header)]
    for p, _, _ in subs:
        inputs += ["-i", str(p)]
    chain = [
        f"[0:v]zoompan=z='{z}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}:s={W}x{H}:fps={fps},"
        f"setsar=1[bg]",
        "[bg][1:v]overlay=0:0[v0]",
    ]
    last = "v0"
    for k, (_, a, b) in enumerate(subs, start=1):
        chain.append(f"[{last}][{k + 1}:v]overlay=0:0:enable='between(t,{a:.3f},{b:.3f})'[v{k}]")
        last = f"v{k}"
    chain.append(f"[{last}]format=yuv420p[vout]")
    run_ffmpeg([*inputs, "-filter_complex", ";".join(chain), "-map", "[vout]", "-frames:v", str(frames),
                "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(out)])


def _pick_bgm(cfg: dict) -> Path | None:
    fixed = cfg["video"].get("bgm_file")
    if fixed:
        track = resolve(fixed)
        if not track.is_file():
            raise FileNotFoundError(f"找不到固定背景音乐：{track}")
        return track
    d = resolve(cfg["video"].get("bgm_dir") or "assets/bgm")
    if not d.exists():
        return None
    files = [p for p in d.iterdir() if p.suffix.lower() in (".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg")]
    return random.choice(files) if files else None


def render_video(cfg: dict, job_dir: Path, script: dict, images: list[Path],
                 audio: list[tuple[Path, float]], day: int) -> Path:
    work = job_dir / "render"
    work.mkdir(exist_ok=True)
    header = work / "header.png"
    render_header(cfg, day, script["topic"], header)

    # 1) 逐场景渲染画面
    scene_files, idx = [], 0
    for si, (scene, img) in enumerate(zip(script["scenes"], images)):
        bg = work / f"bg_{si + 1}.png"
        prepare_background(cfg, img, bg)
        subs, t = [], 0.0
        for line in scene["lines"]:
            _, dur = audio[idx]
            sub_png = work / f"sub_{idx:03d}.png"
            render_subtitle(cfg, line, sub_png)
            subs.append((sub_png, t, t + dur))
            t += dur
            idx += 1
        clip = work / f"scene_{si + 1}.mp4"
        _render_scene(cfg, bg, header, subs, t, si, clip)
        scene_files.append(clip)
        log.info("画面 %d/%d 渲染完成（%.1f 秒）", si + 1, len(images), t)

    # 2) 拼接画面
    (work / "scenes.txt").write_text("".join(f"file '{p.name}'\n" for p in scene_files), encoding="utf-8")
    silent_video = work / "video_noaudio.mp4"
    run_ffmpeg(["-f", "concat", "-safe", "0", "-i", "scenes.txt", "-c", "copy", silent_video.name], cwd=work)

    # 3) 拼接配音 + 混背景音乐
    out = job_dir / "video.mp4"
    _mux_audio(cfg, work, silent_video, audio, out)
    return out


def _mux_audio(cfg: dict, work: Path, silent_video: Path, audio: list[tuple[Path, float]], out: Path) -> None:
    narration = work / "narration.wav"
    concat_wavs([p for p, _ in audio], narration)
    total = sum(d for _, d in audio)
    bgm = _pick_bgm(cfg)
    args = ["-i", str(silent_video), "-i", str(narration)]
    if bgm:
        vol = float(cfg["video"].get("bgm_volume", 0.12))
        fade_st = max(0.0, total - 2.0)
        args += ["-stream_loop", "-1", "-i", str(bgm), "-filter_complex",
                 f"[1:a]aresample=44100,aformat=channel_layouts=stereo,volume=1.6[n];"
                 f"[2:a]aresample=44100,aformat=channel_layouts=stereo,volume={vol},"
                 f"afade=t=in:d=1,afade=t=out:st={fade_st:.2f}:d=2[b];"
                 f"[n][b]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]",
                 "-map", "0:v", "-map", "[a]"]
        log.info("背景音乐：%s", bgm.name)
    else:
        args += ["-map", "0:v", "-map", "1:a", "-af", "aresample=44100,aformat=channel_layouts=stereo,volume=1.6"]
    args += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}", "-movflags", "+faststart",
             str(out)]
    run_ffmpeg(args)
    log.info("视频合成完成：%s（%.1f 秒）", out, total)

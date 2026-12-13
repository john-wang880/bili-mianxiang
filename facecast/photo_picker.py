"""工作台的本期选图。自动制作独立选择当前任务的清晰肖像。"""
import hashlib
import io
import json
import logging
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from .real_image import COMMONS_API, UA, WD_API, _get, commons_metadata
from .research import _wiki, person_setting

MAX_BYTES = 25 * 1024 * 1024
FORMATS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "BMP": ".bmp"}
log = logging.getLogger("facecast")


@lru_cache(maxsize=64)
def _gallery(title, pin):
    wiki = _wiki(title, "en" if title.isascii() else "zh")
    qid = wiki.get("qid")
    if not qid or (pin and pin != qid):
        return {"name": title, "photos": []}
    claims = _get(WD_API, {"action": "wbgetclaims", "entity": qid, "property": "P18"})
    names = [c["mainsnak"].get("datavalue", {}).get("value", "") for c in claims.get("claims", {}).get("P18", [])
             if c.get("rank") != "deprecated"]
    try:
        hits = _get(COMMONS_API, {"action": "query", "list": "search", "srnamespace": 6, "srlimit": 10,
                                 "srsearch": f"haswbstatement:P180={qid}"})
        names.extend(h["title"].removeprefix("File:") for h in hits.get("query", {}).get("search", []))
    except OSError:
        if not any(names):
            raise
    names = list(dict.fromkeys(n.replace("_", " ") for n in names if n))[:16]
    photos = []
    if names:
        data = _get(COMMONS_API, {"action": "query", "titles": "|".join("File:" + n for n in names),
                                  "prop": "imageinfo", "iiprop": "url|extmetadata|mime|size", "iiurlwidth": 1280})
        pages = {p["title"].removeprefix("File:"): p for p in data.get("query", {}).get("pages", [])}
        for name in names:
            images = pages.get(name, {}).get("imageinfo") or []
            if not images or images[0].get("mime") not in ("image/jpeg", "image/png", "image/webp"):
                continue
            info = commons_metadata(name, images[0])
            url = urlsplit(info.get("url") or "") if info else None
            if url and url.scheme == "https" and url.hostname in {"upload.wikimedia.org", "thumb.wikimedia.org"}:
                key = hashlib.sha256((qid + "|" + name).encode()).hexdigest()
                photos.append(dict(info, id=key, wikidata_id=qid, wiki_title=wiki["title"]))
            if len(photos) == 6:
                break
    return {"name": wiki["name"], "photos": photos}


def gallery(cfg, person):
    setting = person_setting(cfg, person)
    if isinstance(setting, dict):
        return _gallery(setting["title"], setting.get("qid"))
    return _gallery(setting, None)


@dataclass
class SelectedPhoto:
    data: bytes
    suffix: str
    info: dict

    def save(self, folder: Path, person: str):
        folder.mkdir(parents=True, exist_ok=True)
        name = "selected-photo" + self.suffix
        (folder / name).write_bytes(self.data)
        (folder / "selected-photo.json").write_text(json.dumps(
            dict(self.info, person=person, local_file=name), ensure_ascii=False), encoding="utf-8")


def checked_photo(data, info):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("请选择不超过 25 MB 的图片。")
    try:
        with Image.open(io.BytesIO(data)) as im:
            suffix = FORMATS.get(im.format)
            if not suffix or im.width * im.height > 40_000_000:
                raise ValueError("请选择常用图片格式，像素数不超过 4000 万。")
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            im.load()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("图片无法读取，请重新选择。") from exc
    return SelectedPhoto(data, suffix, info)


def download_choice(cfg, person, choice_id):
    info = next((p for p in gallery(cfg, person)["photos"] if p["id"] == choice_id), None)
    if not info:
        raise ValueError("该照片不在此人的候选列表中，请重新选择。")
    req = urllib.request.Request(info["url"], headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=25) as response:
        return checked_photo(response.read(MAX_BYTES + 1), dict(info, origin="commons"))


def episode_photo(folder, person, research):
    manifest = folder / "selected-photo.json"
    if not manifest.is_file():
        return None
    info = json.loads(manifest.read_text(encoding="utf-8"))
    qid = info.get("wikidata_id")
    if (person != info.get("person") or research.get("ambiguous")
            or (qid and qid != research.get("wiki", {}).get("qid"))):
        log.warning("本期选图与核实的人物身份不符，使用自动配图。")
        return None
    name = info["local_file"]
    if name not in {"selected-photo" + ext for ext in FORMATS.values()}:
        return None
    return folder / name


def _photo_score(photo):
    """在同一人物的候选中优先单人、正面、清晰的头肩照。无检测结果不等于无人。"""
    from PIL import ImageOps
    import cv2
    import numpy as np
    from .portrait import _haar_faces

    with Image.open(io.BytesIO(photo.data)) as src:
        img = ImageOps.exif_transpose(src).convert("RGB")
    img.thumbnail((960, 960))
    faces = _haar_faces(img)
    if len(faces) > 1:
        return -1
    if not faces:
        return 0
    x,y,w,h = faces[0]
    if min(w, h) < 90:
        return .1
    face = img.crop((x, y, x+w, y+h)).convert("L").resize((160,160))
    sharp = cv2.Laplacian(np.asarray(face), cv2.CV_64F).var()
    return min(w, h)/450 + min(w/img.width, .65)*2 + min(sharp/300, 1.0)


def choose_photo(cfg, person, qid, folder):
    """只对没有手动选图的新任务取样，下载及缓存的清单都要与已核身份相符。"""
    if not qid or (folder / "selected-photo.json").exists():
        return False
    options = gallery(cfg, person)["photos"]
    best, top = None, -1
    for info in options[:4]:
        if info.get("wikidata_id") != qid:
            continue
        try:
            pic = download_choice(cfg, person, info["id"])
            if pic.info.get("wikidata_id") != qid:
                continue
            score = _photo_score(pic)
            if score > top:
                best, top = pic, score
        except (OSError, ValueError):
            continue
    if best is None:
        return False
    best.save(folder, person)
    return True


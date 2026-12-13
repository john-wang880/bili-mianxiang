"""自动找人物的真实画像/照片：维基百科 → 维基共享资源（带作者与许可信息，方便署名）。"""
import hashlib
import json
import logging
import re
import urllib.parse
import urllib.request

from .utils import resolve
from pathlib import Path

log = logging.getLogger("facecast")

UA = "bili-mianxiang/1.0 (personal video tool; uses MediaWiki API)"
ZH_API = "https://zh.wikipedia.org/w/api.php"
WD_API = "https://www.wikidata.org/w/api.php"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"


def _get(url: str, params: dict) -> dict:
    q = urllib.parse.urlencode({**params, "format": "json", "formatversion": 2})
    req = urllib.request.Request(f"{url}?{q}", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def _strip_html(s: str) -> str:
    s = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()
    half = len(s) // 2  # Commons 有时把作者名重复两遍（如 "Unknown author Unknown author"）
    if len(s) > 1 and len(s) % 2 == 1 and s[:half] == s[half + 1:]:
        s = s[:half]
    return s


def _zh_page(name: str) -> dict | None:
    data = _get(ZH_API, {"action": "query", "titles": name, "redirects": 1, "converttitles": 1,
                         "prop": "pageprops"})
    pages = data.get("query", {}).get("pages", [])
    page = pages[0] if pages else None
    if not page or page.get("missing"):
        # 标题不完全一致：搜一下取第一个结果
        hits = _get(ZH_API, {"action": "query", "list": "search", "srsearch": name, "srlimit": 1})
        hits = hits.get("query", {}).get("search", [])
        if not hits:
            return None
        return _zh_page(hits[0]["title"]) if hits[0]["title"] != name else None
    if "disambiguation" in (page.get("pageprops") or {}):
        log.warning("「%s」在维基百科是消歧义页（同名人物多），请手动上传画像", name)
        return None
    return page


def _commons_info(filename: str) -> dict | None:
    data = _get(COMMONS_API, {"action": "query", "titles": f"File:{filename}", "prop": "imageinfo",
                              "iiprop": "url|extmetadata|mime|size", "iiurlwidth": 1600})
    pages = data.get("query", {}).get("pages", [])
    if not pages or "imageinfo" not in pages[0]:
        return None
    return commons_metadata(filename, pages[0]["imageinfo"][0])


def commons_metadata(filename, ii):
    meta = ii.get("extmetadata") or {}
    val = lambda k: _strip_html((meta.get(k) or {}).get("value", ""))  # noqa: E731
    if val("NonFree").lower() == "true":
        return None
    return {
        "file": filename,
        "url": ii.get("thumburl") or ii.get("url"),
        "page": ii.get("descriptionurl"),
        "license": val("LicenseShortName") or "见原页面",
        "license_url": val("LicenseUrl"),
        "artist": val("Artist")[:120],
        "credit": val("Credit")[:120],
    }


def find_real_image(name: str, *, qid: str = "", wiki_title: str = "") -> dict | None:
    """返回 {url, page, license, artist, title} 或 None。"""
    candidates = []
    if not qid:
        page = _zh_page(name)
        if not page:
            return None
        props = page.get("pageprops") or {}
        wiki_title = page.get("title", "")
        qid = props.get("wikibase_item", "")
        if props.get("page_image_free"):
            candidates.append(props["page_image_free"])
    if qid:
        claims = _get(WD_API, {"action": "wbgetclaims", "entity": qid, "property": "P18"}).get("claims", {})
        for c in claims.get("P18", []):
            fn = c.get("mainsnak", {}).get("datavalue", {}).get("value")
            if fn and fn not in candidates:
                candidates.append(fn)
    for fn in candidates:
        info = _commons_info(fn)
        if info and info["url"]:
            info.update(wiki_title=wiki_title, wikidata_id=qid)
            return info
    return None


def fetch_real_image(name: str, out_dir: Path, *, qid: str = "", wiki_title: str = "") -> Path | None:
    """找到就下载到 out_dir/人名.jpg，并把来源写到 人名.json（用于简介署名）。"""
    try:
        info = find_real_image(name, qid=qid, wiki_title=wiki_title)
    except Exception as e:  # noqa: BLE001
        log.warning("查找「%s」的真实画像失败：%s", name, e)
        return None
    if not info:
        log.warning("维基百科没找到「%s」可用的画像", name)
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = ".png" if info["url"].lower().split("?")[0].endswith(".png") else ".jpg"
    out = out_dir / f"{name}{ext}"
    req = urllib.request.Request(info["url"], headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=40) as response:
            data = response.read()
    except OSError as exc:
        log.warning("画像下载暂不可用（%s）", type(exc).__name__)
        return None
    out.write_bytes(data)
    (out_dir / f"{name}.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("已获取真实画像：%s（%s，%s）", info["file"], info["license"], info.get("artist") or "作者不详")
    return out


def credit_line(name: str, people_dir: Path) -> str:
    """简介里的图片署名。"""
    p = people_dir / f"{name}.json"
    if not p.exists():
        return ""
    info = json.loads(p.read_text(encoding="utf-8"))
    if info.get("origin") == "local":
        return ""
    who = f"{info['artist']}，" if info.get("artist") else ""
    credit = f"画像来源：维基共享资源 {info.get('file', '')}（{who}{info.get('license', '')}）"
    links = [info.get(k) for k in ("page", "license_url") if str(info.get(k) or "").startswith(("https://","http://"))]
    return " ".join([credit, *links])


def freeze_portrait(image: Path, job_dir: Path) -> tuple[Path, dict]:
    """把写稿时实际使用的原图和当时的署名留在本期目录。"""
    data = image.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    path = job_dir / f"portrait_source_{digest}{image.suffix.lower()}"
    if not path.is_file() or path.read_bytes() != data:
        path.write_bytes(data)
    return path, {"file": path.name, "sha256": digest, "credit": credit_line(image.stem, image.parent)}


def load_frozen_portrait(source: dict, job_dir: Path, cached: Path | None) -> Path | None:
    """断点恢复时只接受与写稿原图完全相同的内容。"""
    filename = source.get("file", "")
    if not filename or Path(filename).name != filename:
        return None
    local = job_dir / filename
    for path in (local, cached):
        if path and path.is_file():
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() == source.get("sha256"):
                if path != local:
                    local.write_bytes(data)
                return local
    return None

def find_researched_image(cfg: dict, person: str, research: dict) -> Path | None:
    """优先用户提供的图；自动配图须与人物资料使用同一实体。"""
    from .image_gen import find_person_image
    k = cfg["kepu"]
    if research.get("ambiguous") or not k.get("use_person_image", True):
        return None
    folder = resolve(k.get("person_image_dir") or "assets/people")
    wiki = research.get("wiki") or {}
    qid = wiki.get("qid")
    explicit_names = {research["name"], wiki.get("title")}
    for key in dict.fromkeys([research["name"], wiki.get("title"), qid, person]):
        if not key or Path(key).name != key or any(ch in key for ch in '<>:"|?*'):
            continue
        pic = find_person_image(cfg, key)
        if not pic:
            continue
        sidecar = folder / f"{key}.json"
        if not sidecar.exists():
            if key in explicit_names:
                return pic  # 明确用已核对的全名提供的本地图片
            continue
        try:
            meta = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if qid and (meta.get("wikidata_id") == qid or
                    (not meta.get("wikidata_id") and meta.get("wiki_title") == wiki["title"])):
            return pic
    if qid and k.get("real_image_auto", True):
        return fetch_real_image(qid, folder, qid=qid, wiki_title=wiki["title"])
    return None

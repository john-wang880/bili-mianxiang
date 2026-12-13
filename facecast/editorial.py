"""按真实照片准备写稿材料，并与最近十期的肖像口播比对。"""
import json
import logging
import re
from pathlib import Path
from collections import Counter
from difflib import SequenceMatcher

from .classic_evidence import REFERENCES
from .portrait import analyze_image
from .topics import History

log = logging.getLogger("facecast")
GLASSES = re.compile(r"眼镜|镜架|镜片|镜桥|镜框|镜腿|鼻托")
STANDARD = "从面相上来看"


def _independent_text(script):
    """只查原创看图句，书证、栏目固定开头、生平、图源不参与。"""
    result = []
    for sc in script.get("scenes", []):
        if sc.get("section") != "portrait":
            continue
        text = "".join(sc["lines"]).replace(sc.get("book_basis") or "\0", "。")
        for clause in re.split(r"[。？！；]", text.replace(STANDARD, "")):
            part = "".join(c for c in clause if c.isalnum())
            if part:
                result.append(part)
    return result


def recent_scripts(person, history=None):
    items = []
    seen = set()
    for entry in reversed((history or History()).published()):
        name = entry.get("topic")
        if not name or not entry.get("path") or name == person or name in seen:
            continue
        try:
            script = json.loads((Path(entry["path"]) / "script.json").read_text(encoding="utf-8-sig"))
            if not isinstance(script, dict) or not _independent_text(script):
                continue
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        items.append(script)
        seen.add(name)
        if len(items) == 10:
            break
    return items


def repeat_issues(script, previous):
    own = _independent_text(script)
    if not own:
        return []
    text = "".join(own)
    repeated = [s for s,n in Counter(own).items() if n > 1 and len(s) >= 10]
    if repeated:
        return ["同一观察重复出现，保留一次，再补看图依据：" + repeated[0][:32]]
    if len(GLASSES.findall(text)) > 5:
        return ["眼镜相关词超过五次。镜架只能帮助定位，改讲本人面部细节，删掉对配饰的反复描述。"]
    current = "。".join(own)
    for other in previous:
        old = "；".join(_independent_text(other))
        match = SequenceMatcher(None, current, old, autojunk=False).find_longest_match()
        if match.size >= 16:
            return ["本段与近期肖像解读连续重复至少16字，请根据本期照片改写：" +
                    current[match.a:match.a + min(match.size, 40)]]
    return []


def observe(cfg, path, folder, source, name):
    """前置原有视觉定位调用。相同冻结原图复用结果，避免重试或渲染再调模型。"""
    cache = folder / "observations.json"
    key = [source["sha256"], cfg["openai"]["text_model"], name]
    try:
        if cache.exists():
            saved = json.loads(cache.read_text(encoding="utf8"))
            if saved.get("key") == key and isinstance(saved.get("result"), dict):
                return saved["result"]
    except (OSError, ValueError, AttributeError):
        pass
    try:
        result = analyze_image(cfg, path, name) or {}
    except Exception as exc:
        log.warning("独立看图暂不可用（%s），写作和审稿仍须对照原图。", type(exc).__name__)
        return {}
    if result:
        cache.write_text(json.dumps({"key": key, "result": result}, ensure_ascii=False), encoding="utf8")
    return result


def source_keys(research):
    """只接受本期提供的资料。短编号用于降低模型抄错卷名、页码或长链接的概率。"""
    books = {f"B{i}": key for i, key in enumerate(REFERENCES, 1)}
    urls = {f"S{i}": url for i, url in enumerate(research["sources"], 1)
            if isinstance(url, str) and url.startswith(("http://", "https://"))}
    return books, urls


def expand_sources(data, books, urls):
    def expand(item, field, keys):
        if isinstance(item, dict) and isinstance(item.get(field), str):
            key = item[field].strip()
            item[field] = keys.get(key, key)
    for item in data.get("portrait_details") or []:
        expand(item, "classic_source", books)
    expand(data.get("identity_brief"), "source_url", urls)
    for item in data.get("life_facts") or []:
        expand(item, "source_url", urls)


def writing_notes(observation, previous):
    details = observation.get("details") or []
    clues = " ".join(details)
    refs = [key for key, card in REFERENCES.items() if any(term in clues for term in card["features"])]
    recent = []
    for script in previous:
        features = [sc.get("feature","")[:32] for sc in script["scenes"] if sc.get("section") == "portrait"]
        recent.append({"观察位置":features, "整体观感":(script.get("visual_argument") or {}).get("impression","")[:72],
                       "眼镜相关词次数":len(GLASSES.findall("".join(_independent_text(script))))})
    return ("\n先独立看清本图，再选能解释同一个反差的两至三处。下列资料只作提示，不能替代原图或原页。"
            "近十期记录只用于避重，不照搬旧片角度、句型、人物或事实。相同术语可用，但要有本图独有的观察。"
            "\n" + json.dumps({"本图候选观察":details,"可优先核对的书页":refs,"近十期":recent}, ensure_ascii=False))


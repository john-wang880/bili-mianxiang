"""经人工校读的相书影印页和科普稿的段内书证核验。"""
import json
import re
from pathlib import Path

REFERENCE_DIR = Path(__file__).resolve().parents[1] / "references" / "相书"
with (REFERENCE_DIR / "已核书证.json").open(encoding="utf-8") as handle:
    REFERENCES = {item["source"]: item for item in json.load(handle)}

FIRST_PERSON = re.compile(
    r"我|咱[们們]?|俺|(?:^|[“「『，。？！：\s])本人(?=也|曾|以|认|認|觉|覺|当|當|将|將|在|是)|笔者|筆者|鄙人|吾(?:等|辈|輩|以为|以為|观|觀|曾|将|將|自|之)"
    r"|(?:^|[“「『，。？！：\s])(?:吾|余|予|在下)(?=曾|以|谓|謂|观|觀|當年|当年|親|亲|见|見)"
    r"|(?:^|[“「『\"])I\b|\b(?:I['’](?:m|ve|ll|d)|I\s+(?:am|was|think|see|saw|feel|have|had|remember|believe)|"
    r"we|our|ours|ourselves|myself|my|mine|me)\b", re.IGNORECASE)
BOOK_TITLES = tuple("《" + name + "》" for name in dict.fromkeys(x["book"] for x in REFERENCES.values()))


def first_person(value):
    """同时检查引语和字段文本，保留原句供编辑改写。"""
    if isinstance(value, str):
        return FIRST_PERSON.search(value)
    if isinstance(value, dict):
        value = value.values()
    if value is None or isinstance(value, (bool, float, int)):
        return None
    return next((match for item in value if (match := first_person(item))), None)


def catalog_prompt():
    return "\n".join(f"{ref}（上海文明书局印行本）：{card['meaning']}" for ref, card in REFERENCES.items())


def evidence_issues(portrait):
    cited = []
    previous_book = None
    for scene in portrait:
        ref = scene.get("classic_source", "")
        lines = scene["lines"]
        if not ref:
            if scene.get("book_basis") or any(term in line for term in (*BOOK_TITLES, "相书", "相法", "古相书") for line in lines):
                return ["旁白提到古籍时，请选择实际支持这句话的已核书页。"]
            previous_book = None
            continue
        card = REFERENCES.get(ref)
        if not card:
            return ["这条相书出处不在已读影印页中，改选有据的部位或删去归属。"]
        basis, detail = scene.get("book_basis", ""), scene.get("photo_detail", "")
        title = "《" + card["book"] + "》"
        attributions = (title, "同书", "这本书") if previous_book == card["book"] else (title,)
        spoken = "".join(lines)
        if (not basis or basis not in spoken or not any(a in basis for a in attributions)
                or not any(term in basis for term in card["terms"])):
            return [f"请在本段实际念出{title}的概念和归属，并把对应原句填入 book_basis。"]
        if (len(detail) < 5 or detail == basis or detail not in spoken
                or not any(feature in detail for feature in card["features"])):
            return ["请用同一段中实际念出的一句话，把书上所说的位置或线条对应到本期照片。"]
        cited.append(scene)
        previous_book = card["book"]
    if len(cited) * 2 <= len(portrait) or character_count(cited) * 2 <= character_count(portrait):
        return ["有段内书证且能对应照片的部分须超过肖像段数和肖像字数的一半。素材不足时少选部位，删去无法落实的解释。"]
    return []


def cited_pages(scenes):
    """只附本稿实际用到的原书页；顺序与旁白一致，同页不重复。"""
    seen = set()
    for scene in scenes:
        ref = scene.get("classic_source")
        if ref not in REFERENCES:
            continue
        for scan in REFERENCES[ref]["scans"]:
            if scan not in seen:
                seen.add(scan)
                yield ref, REFERENCE_DIR / "书页" / (scan + ".png")



def character_count(scenes):
    return sum(ch.isalnum() for sc in scenes for line in sc["lines"] for ch in line)

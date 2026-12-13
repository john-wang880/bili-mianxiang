"""日更口播的分段、出处与篇幅检查。各段的句子也直接用于字幕和配音。"""

import re

from .classic_evidence import evidence_issues, first_person

TRANSITION = "从面相上来看"


PORTRAIT_RULES = """姓名和生卒年份由程序在片头显示并作为第一句旁白播报。之后只用一至两句可靠来源支持的简短身份介绍。肖像第一句必须从“从面相上来看，”开始，随即给出全图观感。以此贯穿各段：先判断，再用具体可见的形状与核过的书页解释，补一处由光线、角度或表情造成的反差，收束回同一判断。具体年龄和经历放在结尾。不要逐个报五官或先讲一遍方法。
片头之后先连续写肖像，再以生平收尾。选二至四个在这张原图上真正清楚、彼此不同的细节；依画面选择，不必逐项报五官。
每期只回答一个看照片就能验证的问题。第一句点明这张脸最有意思的地方，下一句就让人看见依据。主图固定，不要求观众用手遮挡、缩放、暂停，也不预告画面会动。直接说哪里比哪里更亮、哪一边先弯，按实际照片选说法。衣领、眼镜等道具只在定位时顺带一提。
每换一段，接住上段还没说清的地方。书页给出比较方法或位置，照片给出本期答案。书里只标位置，就只把位置归给书。用日常说法讲清术语，随即点出本图哪两处有什么差别，这个差别怎样影响第一眼的观感。收尾让听众多看懂一处，别把开头换个说法再念一遍。尾段从片头身份提到的作品或具体行动切入，讲清做了什么、后来怎样，不用五官牵出生平。
脚本文字不得含“我”（含“我们”、嵌入句子及直接引语），不得改用“笔者”“咱们”等第一人称表达。
至少两段有书证，且须超过肖像段数和肖像字数的一半。每个这样的段落都要在口播中说出书名及已核概念，紧接着对照片作具体观察；连续使用同一本书可以说“同书”。book_basis、photo_detail 分别摘录本段中实际念出的书证与看图文字。单报书名、只在简介挂书单、堆与图无关的术语都不算。只使用提供的已校读页；仅凭图示对照线条，不将被摄者定为某种相型。不能落实到图上的部位就删掉。无对应原页的个别段落可以只描述照片，出处和 book_basis 留空。版次和扫描页在简介注明，无需逐段报页码。
所有人物均适用：不由相貌或古书断语推测性格、能力、健康、命运或经历，不用生平或成就来印证面相；不加免责或方法自辩。
肖像约占全篇字数与配音时间的70%～80%，目标75%；结尾仅讲二至三件核实的生平事实，连同片头姓名年份和简短身份约20%～30%，目标25%。每条事实绑定检索材料中的原始网址，简介列出处，不朗读网址。"""


WRITING_GUIDE = """把这期讲给一个正和你看同张照片的朋友听。下面仅示范改句，例中细节不属于本期材料，勿套用。
把空泛的“表情很有层次”落到能指给人看的地方。比如“乍看像是抿着嘴在笑。嘴角两边都合上了，正中间却还留着一道细缝。”
只说“《神相水镜集》里讲过眉毛的长短”，听众不知道看什么。若本图确实看得清，可以这样接：“《神相水镜集》讲眉毛的长短，拿眼尾来比。照片里，顺着眼尾往上看，眉梢还往外多出了一小截。”前一句交代书里的比法，后一句才是看图所得。
换一张脸就重选角度，不预设要讲嘴或眉。别给照片编前因后果，别猜画外有人说了什么。
交稿前默读一遍。把“值得注意的是”“还有一个地方”“再仔细看就会发现”换成具体部位或动作。删掉只重复上一句的解释。删掉一段仍不影响主线，就换成能回答本期问题的证据，材料不足宁可短。直接交成稿，不输出提纲或改稿过程。"""


REVIEW_GUIDE = """按正常语速从头听一遍。下列问题妨碍理解时列入 issues：开头抛出判断后长时间绕着道具打转，要求观众遮挡或缩放固定画面才能听懂，整段同义复述而没有新依据，念完术语便换话题，或把画外故事当作解释。逐条摘出问题原句，给出可执行的删改方向。保留能补充证据的前后照应。个别用词偏好和可选润色只放 notes。"""


def read_sections(data):
    """模型输出的块保持原顺序，不让后续剪辑打散部位与各自的依据。"""
    intro = data.get("identity_brief")
    if not isinstance(intro, dict) or not isinstance(intro.get("source_url"), str):
        raise ValueError("身份简介需要核查材料中的出处")
    lines = intro.get("lines")
    if not isinstance(lines, list) or not all(isinstance(line, str) and line.strip() for line in lines):
        raise ValueError("身份简介应含一至两句短句")
    scenes = [{"section": "intro", "source_url": intro["source_url"], "lines": lines}]
    for key, kind, label in (("portrait_details", "portrait", "feature"), ("life_facts", "life", "source_url")):
        items = data.get(key)
        if not isinstance(items, list):
            raise ValueError(f"需返回 {key} 数组")
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get(label), str):
                raise ValueError(f"{key} 缺少 {label}")
            lines = item.get("lines")
            if not isinstance(lines, list) or not lines or not all(isinstance(x, str) and x.strip() for x in lines):
                raise ValueError(f"{key} 中每一项都需要非空旁白句子")
            scene = {"section": kind, label: item[label].strip(), "lines": lines}
            if kind == "portrait":
                for field in ("classic_source", "book_basis", "photo_detail"):
                    scene[field] = str(item.get(field) or "").strip()
            scenes.append(scene)
    return scenes


def balance(script, opening, seconds=None):
    """字数只数汉字、字母和数字；实测时逐句使用最终 WAV 的时长。分母包含身份行。"""
    totals = {"portrait": 0, "life": 0}
    durations = iter(seconds) if seconds is not None else None
    for scene in script["scenes"]:
        section = "life" if scene["section"] in ("identity", "intro") else scene["section"]
        for line in scene["lines"]:
            amount = sum(ch.isalnum() for ch in line) if durations is None else next(durations)
            totals[section] += amount
    if durations is None and not any(s["section"] == "identity" for s in script["scenes"]):
        totals["life"] += sum(ch.isalnum() for ch in opening)
    total = sum(totals.values())
    return {key: amount / total for key, amount in totals.items()}


def in_range(shares):
    return .70 <= shares["portrait"] <= .80 and .20 <= shares["life"] <= .30


def structure_issues(script, research, opening):
    scenes = [s for s in script["scenes"] if s.get("section") not in ("identity", "intro")]
    intro = [s for s in script["scenes"] if s.get("section") == "intro"]
    portrait = [s for s in scenes if s.get("section") == "portrait"]
    life = [s for s in scenes if s.get("section") == "life"]
    if not 2 <= len(portrait) <= 4 or not 2 <= len(life) <= 3 or scenes != portrait + life:
        return ["按顺序给出二至四个肖像细节，最后给二至三条生平事实，每条分别成块。"]
    identity = [s for s in script["scenes"] if s.get("section") == "identity"]
    if len(intro) != 1 or not 1 <= len(intro[0]["lines"]) <= 2:
        return ["姓名年份之后须有一至两句简短身份。"]
    if (identity and (len(identity) != 1 or identity[0]["lines"] != [opening])
            or script["scenes"] != identity + intro + portrait + life):
        return ["按姓名年份、简短身份、肖像、生平的顺序写作。"]
    for line in intro[0]["lines"]:
        if len(line) > 50 or len(re.findall(r"[。！？!?]", line.rstrip("。！？!?"))) or re.search(r"(?:岁|歲)|(?:大家好|欢迎|本期|今天来|本集|你好)", line):
            return ["片头仅简述身份，每句只说明一项，不展开生平或招呼。"]
    visual = script.get("visual_argument", {})
    impression, contrast, closing = (visual.get(k) for k in ("impression", "contrast", "closing"))
    spoken = [line for scene in portrait for line in scene["lines"]]
    if (not all(isinstance(x, str) and x for x in (impression, contrast, closing))
            or not spoken[0].startswith(TRANSITION + "，" + impression)
            or contrast not in spoken[1:-1] or spoken[-1] != closing
            or len({impression, contrast, closing}) != 3
            or sum(line.count(TRANSITION) for sc in script["scenes"] for line in sc["lines"]) != 1):
        return ["用固定转场引出全图观感，并将实念的对照句、末句分别记入 visual_argument。"]
    features = {s.get("feature", "").strip() for s in portrait}
    if "" in features or len(features) != len(portrait):
        return ["每个观察块应标出一个不同的可见细节。"]
    sources = {url for url in research.get("sources", []) if isinstance(url, str) and url.startswith(("https://", "http://"))}
    if any(s.get("source_url") not in sources for s in intro + life):
        return ["给每一条生平事实填写本期核查材料中实际支持它的完整来源网址。"]
    if first_person(script):
        return ["稿件含第一人称，含引语在内都须改为中性叙述。"]
    issues = evidence_issues(portrait)
    if issues:
        return issues
    shares = balance(script, opening)
    if not in_range(shares):
        return [f"含生卒年份，肖像占字数 {shares['portrait']:.1%}、生平占 {shares['life']:.1%}；调整至约75%和25%。"]
    return []


def source_note(script):
    refs = [s.get("classic_source") or s.get("source_url") for s in script["scenes"]]
    return "\n".join(dict.fromkeys((x + "（上海文明书局印行本）" if x.startswith("《") else x) for x in refs if x))

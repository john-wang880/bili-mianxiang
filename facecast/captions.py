"""一句录一次，按语意、停顿和实测 WAV 时长独立排字幕。"""
from dataclasses import dataclass
from pathlib import Path
import re
import wave

import numpy as np


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str
    section: str
    scan: str = ""


_TAIL = "，。、；：,.;:！？!?…"
_UNITS = re.compile(r"《[^《》]{1,15}》|[A-Za-z0-9]+(?:[.\-·][A-Za-z0-9]+)*|"
                    r"(?:公元前)?[一二三四五六七八九十百零〇\d]{2,5}[年月日岁]|"
                    r"[这那]?[一二两三四五六七八九十][只条片个道颗张幅本种处段块台年]|从面相上来看|上停|中停|下停|命宫|山根|金覆|金载|上唇|下唇|上眼睑|下眼睑|"
                    r"电子游戏|电视游戏机|原型机|控制器|家庭电视|眼睛|目光|眼镜|眉毛|鼻梁|鼻尖|下巴|嘴角|眉心|眉头|眉尾|嘴唇|额头|眼白|眼珠|"
                    r"左边|右边|上面|下面|照相|照片|镜头|正中|画面|旁边|一眼|这个|那只|这样")


def break_costs(text):
    costs = [20.] * (len(text) + 1)
    for i in range(1, len(text)):
        a, b = text[i - 1], text[i]
        if a in "。！？；!?;":
            costs[i] = -5
        elif a in _TAIL + "”」》 ":
            costs[i] = 0
        elif b in "把让却也就从往还再跟像能带" or text[i:i+2] in ("多看", "怎么", "给了", "还是"):
            costs[i] = 13
        elif a in "了上下" and b != "看":
            costs[i] = 16
        if a in "把从一跟让朝向到第往在看这那很个也又有和他她" or b in "的了过着们":
            costs[i] += 8
        if a in "《“（「·" or b in _TAIL + "》”）」· ":
            costs[i] = 500
    for match in _UNITS.finditer(text):
        for i in range(match.start() + 1, match.end()):
            costs[i] = max(60, costs[i])
    costs[-1] = 0
    return costs


def split_caption(text, seconds):
    """动态规划，标点、完整书名和年份优先。返回原句连续切片，不改配音。"""
    n = len(text)
    if len(text.rstrip(_TAIL)) <= 18 and seconds <= 4.4:
        return [text]
    costs = break_costs(text)
    transition = "从面相上来看，"
    if text.startswith(transition):
        costs[len(transition)] = -6.
    best = [(0., 0)]
    for end in range(1, n + 1):
        options = []
        for start in range(max(0, end - 20), end):
            piece = text[start:end]
            size = len(piece.rstrip(_TAIL))
            if not size or (size > 18 and (size != 19 or "，" not in piece[:-1])):
                continue
            dur = seconds * (end - start) / n
            penalty = .052 * (size - 14)**2 + max(0,10-size) * 1.4 + 1.1 * (dur - 3)**2
            penalty += max(0, 7 - size)**2 + 2 * max(0, dur - 4)**2
            penalty += 14 * sum(piece[:-1].count(ch) for ch in "。！？；")
            options.append((best[start][0] + costs[end] + penalty, start))
        best.append(min(options, default=(1e6, end - 1)))
    result = []
    while n:
        start = best[n][1]
        result.append(text[start:n])
        n = start
    return result[::-1]


def _pauses(path):
    """取 20 ms 能量窗，短静音只作就近吸附，不把尾部留白分配给下一句。"""
    with wave.open(str(path), "rb") as f:
        if f.getsampwidth() != 2 or f.getnchannels() != 1:
            return []
        hop = f.getframerate() // 50
        data = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2")
    if data.size < hop:
        return []
    samples = data[:len(data)//hop*hop].astype(np.float32).reshape(-1, hop)
    rms = np.sqrt(np.mean(samples ** 2, axis=1))
    quiet = rms < max(60, np.percentile(rms, 90) * .055)
    edges = np.flatnonzero(np.diff(np.r_[0, quiet, 0])).reshape(-1, 2)
    return [(a / 50, b / 50) for a, b in edges if b - a >= 4]


def _weight(text):
    return sum(1 if c.isalnum() else 1.45 if c in _TAIL else .1 for c in text)


def timed_parts(line: str, path: Path, seconds: float, *, identity=False):
    parts = [line] if identity else split_caption(line, seconds)
    bounds = [0.]
    if len(parts) > 1:
        pauses = _pauses(path)
        finish = seconds
        if pauses and pauses[-1][1] >= seconds - .04 and pauses[-1][0] > seconds * .6:
            finish = pauses.pop()[0]
        weights = [_weight(p) for p in parts]
        gap = min(1.15, seconds / len(parts) * .70)
        for i, piece in enumerate(parts[:-1], 1):
            expected = finish * sum(weights[:i]) / max(1., sum(weights))
            lo, hi = bounds[-1] + gap, seconds - gap * (len(parts) - i)
            radius = .60 if piece[-1] in _TAIL else .22
            nearby = [(a+b)/2 for a, b in pauses if lo <= (a+b)/2 <= hi and abs((a+b)/2 - expected) <= radius]
            t = min(nearby, key=lambda x: abs(x - expected), default=expected)
            bounds.append(min(hi, max(lo, t)))
    bounds.append(seconds)
    return list(zip(bounds[:-1], bounds[1:], parts, strict=True))


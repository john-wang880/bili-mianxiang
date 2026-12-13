"""配音：逐句合成，拿到每句的精确时长，用来对齐字幕和画面。"""
import asyncio
import hashlib
import json
import logging
import re
import wave
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .utils import run_ffmpeg

log = logging.getLogger("facecast")

SAMPLE_RATE = 24000


def _spoken_line(text: str) -> str:
    """片头的年份栏按中文习惯念，画面继续显示原来的全名和年份。"""
    years = re.fullmatch(r"([^（）\n]+)（(\d{3,4})年—(?:(\d{3,4})年|(至今))）。", text)
    if not years:
        return text
    name, birth, death, living = years.groups()
    digits = str.maketrans("0123456789", "零一二三四五六七八九")
    if living:
        return f"{name}，{birth.translate(digits)}年至今。"
    return f"{name}，{birth.translate(digits)}年至{death.translate(digits)}年。"


@contextmanager
def _recording(destination: Path):
    """只把成功写完并能完整解码的录音放进缓存。"""
    with TemporaryDirectory(dir=destination.parent) as directory:
        pending = Path(directory) / "voice.mp3"
        yield pending
        run_ffmpeg(["-xerror", "-i", str(pending), "-map", "0:a:0", "-f", "null", "-"])
        pending.replace(destination)


async def _edge_all(items: list[tuple[str, Path]], voice: str, rate: str) -> None:
    import edge_tts

    for text, path in items:
        if path.exists() and path.stat().st_size > 0:
            continue
        for attempt in range(1, 4):
            try:
                with _recording(path) as pending:
                    # 服务端偶尔保持连接却不送音频，按这句的长度给整次请求设限。
                    await asyncio.wait_for(edge_tts.Communicate(text, voice, rate=rate).save(str(pending)),
                                           timeout=max(45, len(text) * 0.5))
                break
            except Exception as e:  # noqa: BLE001
                log.warning("edge-tts 第 %d 次失败（%s）：%s", attempt, text[:12], e)
                await asyncio.sleep(2 * attempt)
        else:
            raise RuntimeError(f"edge-tts 合成失败：{text}")


def _openai_all(cfg: dict, items: list[tuple[str, Path]]) -> None:
    from .llm import get_client

    t = cfg["tts"]
    client = get_client("TTS")
    for text, path in items:
        if path.exists() and path.stat().st_size > 0:
            continue
        kwargs = {"model": t["openai_model"], "voice": t["openai_voice"], "input": text, "response_format": "mp3"}
        if "gpt-4o" in t["openai_model"] and t.get("openai_instructions"):
            kwargs["instructions"] = t["openai_instructions"]
        with _recording(path) as pending:
            with client.audio.speech.with_streaming_response.create(**kwargs) as resp:
                resp.stream_to_file(pending)


def _silent(path: Path, seconds: float) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(b"\x00\x00" * int(seconds * SAMPLE_RATE))


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def narration_tempo(value) -> float:
    tempo = float(value)
    if not 0.5 <= tempo <= 100:
        raise ValueError("旁白倍率超出 atempo 支持的范围（0.5～100）")
    return tempo


def synthesize(cfg: dict, lines: list[str], job_dir: Path) -> list[tuple[Path, float]]:
    """返回每句对应的 (wav路径, 时长)，wav 末尾已经带上句间停顿。"""
    t = cfg["tts"]
    provider = t["provider"]
    tempo = narration_tempo(t.get("narration_tempo", 1.0))
    gap = float(t.get("gap_seconds", 0.25))
    audio_dir = job_dir / "audio"
    audio_dir.mkdir(exist_ok=True)

    voices = audio_dir / "voices"
    voices.mkdir(exist_ok=True)
    if provider == "openai":
        settings = [provider, t["openai_model"], t["openai_voice"], t.get("openai_instructions")]
    elif provider == "edge":
        settings = [provider, t["edge_voice"], t["edge_rate"]]
    else:
        settings = [provider]
    raw = []
    for line in lines:
        text = _spoken_line(line)
        encoded = json.dumps([settings, text], ensure_ascii=False).encode("utf-8")
        digest = hashlib.sha256(encoded).hexdigest()
        raw.append((text, voices / f"{digest}.mp3"))
    if provider == "edge":
        asyncio.run(_edge_all(raw, t["edge_voice"], t["edge_rate"]))
    elif provider == "openai":
        _openai_all(cfg, raw)
    elif provider != "silent":
        raise ValueError(f"未知的 tts.provider：{provider}")

    portrait_start = next((i for i, (text, _) in enumerate(raw) if text.startswith("从面相上来看")), None)
    result = []
    with TemporaryDirectory(dir=audio_dir) as directory:
        original = Path(directory) / "original.wav"
        adjusted = Path(directory) / "adjusted.wav"
        for i, (text, mp3) in enumerate(raw):
            wav = audio_dir / f"line_{i:03d}.wav"
            pause = min(gap, 0.06) if text.endswith(("，", ",", "：", ":", "；", ";")) else gap
            if portrait_start is not None and i in (0, portrait_start - 1):
                pause = max(pause, 0.32 * tempo)
            if provider == "silent":
                _silent(original, max(1.2, len(text) * 0.22) + pause)
            else:
                run_ffmpeg(["-i", str(mp3), "-af", f"apad=pad_dur={pause}", "-ar", str(SAMPLE_RATE), "-ac", "1",
                            "-c:a", "pcm_s16le", str(original)])
            output = original
            if tempo != 1.0:
                # 从含停顿的原句生成，固定采样数避免每句 WSOLA 尾差积累到整片。
                with wave.open(str(original), "rb") as src:
                    frames = round(src.getnframes() / tempo)
                run_ffmpeg(["-i", str(original), "-af", f"atempo={tempo},apad,atrim=end_sample={frames}",
                            "-c:a", "pcm_s16le", str(adjusted)])
                output = adjusted
            output.replace(wav)
            result.append((wav, wav_duration(wav)))
    log.info("配音完成：%d 句，共 %.1f 秒（%s，旁白 %.2f×）", len(result), sum(d for _, d in result), provider, tempo)
    return result


def concat_wavs(wavs: list[Path], out: Path) -> None:
    with wave.open(str(out), "wb") as dst:
        for i, p in enumerate(wavs):
            with wave.open(str(p), "rb") as src:
                if i == 0:
                    dst.setparams(src.getparams())
                dst.writeframes(src.readframes(src.getnframes()))

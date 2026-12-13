from openai import OpenAI

from .config import env


def get_client(kind: str | None = None) -> OpenAI:
    """kind: None=文案, 'IMAGE'=配图, 'TTS'=配音。可在 .env 中给不同用途配置不同 key/中转地址。"""
    key = env("API_KEY", kind)
    if not key or "在这里填" in key:
        raise RuntimeError("未配置 OPENAI_API_KEY：请打开项目根目录的 .env 填写")
    # 留空时显式用官方地址：否则 SDK 会去读空的 OPENAI_BASE_URL 环境变量而报错
    base = env("BASE_URL", kind) or "https://api.openai.com/v1"
    return OpenAI(api_key=key, base_url=base, timeout=600, max_retries=2)

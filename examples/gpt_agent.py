"""让 GPT 用自然语言操控「一日一面相」工作台（function calling 示例）。

先启动工作台（start_app.bat），再运行：
    .venv\\Scripts\\python.exe examples\\gpt_agent.py
然后直接说："做一期刘备，重点讲他的大耳朵，做完定时明早7点发"
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from facecast.config import load_config  # noqa: E402
from facecast.llm import get_client  # noqa: E402

cfg = load_config()  # 会顺便加载 .env
BASE = os.getenv("APP_URL", f"http://127.0.0.1:{os.getenv('APP_PORT', '8765')}")


def call_api(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return {"error": e.code, "detail": json.loads(e.read() or b"{}").get("detail")}


def wait_for_episode(episode_id: str, timeout_s: int = 600):
    """轮询直到这一期做完（生成完/投稿完/失败）。"""
    end = time.time() + timeout_s
    while time.time() < end:
        ep = call_api("GET", f"/api/episodes/{urllib.parse.quote(episode_id)}")
        if ep.get("status") not in ("queued", "running", "uploading"):
            ep.pop("logs", None)
            return ep
        print(f"  …{ep.get('person')} {ep.get('status_label')} {ep.get('stage_label') or ''}", flush=True)
        time.sleep(8)
    return {"status": "timeout", "id": episode_id}


TOOLS_IMPL = {
    "get_status": lambda a: call_api("GET", "/api/status"),
    "create_episode": lambda a: call_api("POST", "/api/episodes", a),
    "get_episode": lambda a: call_api("GET", f"/api/episodes/{urllib.parse.quote(a['episode_id'])}"),
    "wait_for_episode": lambda a: wait_for_episode(a["episode_id"], a.get("timeout_s", 600)),
    "list_episodes": lambda a: call_api("GET", f"/api/episodes?limit={a.get('limit', 10)}"),
    "publish_episode": lambda a: call_api("POST", f"/api/episodes/{urllib.parse.quote(a['episode_id'])}/publish",
                                          {"publish_at": a.get("publish_at")}),
    "get_queue": lambda a: call_api("GET", "/api/queue"),
    "add_to_queue": lambda a: call_api("POST", "/api/queue", a),
}


def _fn(name, desc, props=None, required=None):
    return {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": props or {}, "required": required or []}}}


TOOLS = [
    _fn("get_status", "查看工作台配置、模型、B站投稿是否就绪、队列"),
    _fn("create_episode", "输入人物，开始制作一期视频（约2~5分钟）",
        {"person": {"type": "string"}, "note": {"type": "string", "description": "本期角度，可空"},
         "upload": {"type": "boolean", "description": "做完是否直接投稿"},
         "publish_at": {"type": "string", "description": "定时发布 'YYYY-MM-DD HH:MM'，可空"}}, ["person"]),
    _fn("wait_for_episode", "等待某一期制作/投稿完成并返回结果", {"episode_id": {"type": "string"}}, ["episode_id"]),
    _fn("get_episode", "查看某一期的进度、文案", {"episode_id": {"type": "string"}}, ["episode_id"]),
    _fn("list_episodes", "列出最近的作品", {"limit": {"type": "integer"}}),
    _fn("publish_episode", "把已生成的一期投稿到B站，可定时",
        {"episode_id": {"type": "string"}, "publish_at": {"type": "string"}}, ["episode_id"]),
    _fn("get_queue", "查看待发人物队列"),
    _fn("add_to_queue", "把人物加入每日队列", {"name": {"type": "string"}, "note": {"type": "string"}}, ["name"]),
]

SYSTEM = ("你是B站「一日一面相」频道的运营助理，通过工具操控视频工作台。"
          "用户说做哪个人，就 create_episode，然后 wait_for_episode，做完把标题、文案要点和状态告诉用户。"
          "只有用户明确要求发布时才投稿。现在时间：" + time.strftime("%Y-%m-%d %H:%M"))


def main():
    client = get_client()
    model = cfg["openai"]["text_model"]
    messages = [{"role": "system", "content": SYSTEM}]
    print(f"GPT 操控台（{model}），输入需求，回车发送；空行退出。")
    while True:
        try:
            text = input("\n你：").strip()
        except EOFError:
            break
        if not text:
            break
        messages.append({"role": "user", "content": text})
        while True:
            resp = client.chat.completions.create(model=model, messages=messages, tools=TOOLS)
            msg = resp.choices[0].message
            messages.append(msg.model_dump(exclude_none=True))
            if not msg.tool_calls:
                print("\nGPT：" + (msg.content or ""))
                break
            for tc in msg.tool_calls:
                args = json.loads(tc.function.arguments or "{}")
                print(f"  → {tc.function.name}({json.dumps(args, ensure_ascii=False)})", flush=True)
                result = TOOLS_IMPL[tc.function.name](args)
                messages.append({"role": "tool", "tool_call_id": tc.id,
                                 "content": json.dumps(result, ensure_ascii=False)[:6000]})


if __name__ == "__main__":
    main()

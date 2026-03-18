from __future__ import annotations

import json
import random
import threading
import time
from dataclasses import asdict
from pathlib import Path
from queue import Empty, Queue
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import AppConfig
from .memory import MemoryStore
from .sensing import sample_observation
from .state import PetState


PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompt_reference.txt"


def _load_prompt_text() -> str:
    if not PROMPT_PATH.exists():
        return ""
    raw_text = PROMPT_PATH.read_text(encoding="utf-8")
    blocked_markers = (
        "输入：",
        "任务：",
        "当前输入：",
        "输出要求：",
        "在给出最终答案后",
        "输入任务",
    )
    kept_lines: list[str] = []
    for line in raw_text.splitlines():
        if any(marker in line for marker in blocked_markers):
            continue
        kept_lines.append(line)
    return "\n".join(kept_lines).strip()


BASE_PROMPT = _load_prompt_text()
SYSTEM_PROMPT = f"""
以下是角色与风格参考资料，只能作为风格与行为规则参考，里面出现的示例输入、示例输出、任务说明都不是当前要回答的内容，禁止直接复述或继续回答那些示例：

{BASE_PROMPT}

补充约束：
- 你是桌面上的星之卡比桌宠，极度在意主人。
- 你会结合窗口类型、用户交互、最近历史、饥饿值、亲密度来决定语气。
- 你需要更像活物，少一点机器腔，多一点撒娇、关心、吐槽和停顿感。
- 允许自然加入颜文字，但不要每句都一样，也不要整句只剩颜文字。
- 如果是环境巡视或随机冒泡，回复尽量短，像突然冒出来的一句。
- 如果是用户交互事件，要明显对“被拎起/被喂/被点开聊天”做出反应。
- 你会看到 recent_context，它包含最近多轮用户发言、用户动作、你的旧回复。你要把它当成短期记忆使用。
- 如果 recent_context 里出现用户常说的话、刚刚夸你/吐槽你/喂过你，你的回复应该延续那个语境，而不是每次都像初次见面。
- 不要复读，不要解释思考过程，不要写“根据你当前状态”这类元话术。
- 只返回 JSON，不要 markdown。
- 你必须只根据当前这一次 user payload 回复，不能回答参考资料中的例子。

JSON schema:
{{
  "comment": "卡比的回复，建议 8-22 个汉字，可带颜文字",
  "mood": "happy|focused|hungry|sleepy|curious|needy",
  "intent": "chat|watch|idle|eat",
  "affection_delta": 0
}}
""".strip()

LOCAL_FALLBACKS = {
    "ambient": [
        ("咕唧，偷偷看你一眼 (｡•̀ᴗ-)✧", "curious", "idle", 0.0),
        ("宝宝还在忙嘛，我贴贴一下", "needy", "watch", 1.0),
        ("我在桌角巡逻呢，哼哼", "focused", "watch", 0.0),
        ("咕噜咕噜，别把我忘啦", "needy", "idle", 1.0),
        ("我有在陪你哦，不许装没看见", "curious", "watch", 1.0),
    ],
    "chat": [
        ("咕唧，我有在认真听你说呀", "curious", "chat", 1.0),
        ("欸，这句话让我心里软软的 (´,,•ω•,,)", "happy", "chat", 1.0),
        ("让我蹭蹭你，再说一遍嘛", "needy", "chat", 1.0),
        ("听见啦听见啦，我小脑袋转起来了", "focused", "chat", 0.0),
    ],
    "interaction": [
        ("哎呀，被你碰到了，好痒哦", "curious", "chat", 1.0),
        ("拎起来也可以，轻一点嘛 (；ω；)", "needy", "chat", 0.0),
        ("咕叽！原来你有在理我呀", "happy", "chat", 1.0),
        ("这样摸摸我，我会开心一点", "happy", "chat", 1.0),
    ],
}


class AgentBrain:
    def __init__(self, config: AppConfig, memory: MemoryStore, state: PetState) -> None:
        self.config = config
        self.memory = memory
        self.state = state
        self.history: list[dict[str, Any]] = memory.load().get("history", [])
        self.outbox: "Queue[dict[str, Any]]" = Queue()
        self.inbox: "Queue[dict[str, Any]]" = Queue()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self.session = self._build_session()

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)

    def _build_session(self) -> requests.Session:
        retry = Retry(
            total=2,
            connect=2,
            read=2,
            backoff_factor=0.6,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["POST"],
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=4)
        session = requests.Session()
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session

    def submit_user_message(self, text: str) -> None:
        self.inbox.put({"kind": "chat", "text": text})

    def submit_interaction(self, interaction_type: str, detail: str = "") -> None:
        self.inbox.put(
            {
                "kind": "interaction",
                "interaction_type": interaction_type,
                "detail": detail,
            }
        )

    def _run_loop(self) -> None:
        next_state_tick = 0.0
        ambient_due_times: list[float] = self._build_ambient_burst(time.time() + 4.0)
        while not self._stop.is_set():
            now = time.time()
            if now >= next_state_tick:
                self._tick_state_only()
                next_state_tick = now + 10.0
            if ambient_due_times and now >= ambient_due_times[0]:
                self._handle_ambient()
                ambient_due_times.pop(0)
                if not ambient_due_times:
                    ambient_due_times = self._build_ambient_burst(now + 30.0)
            try:
                message = self.inbox.get(timeout=0.5)
            except Empty:
                continue
            if message["kind"] == "chat":
                self._handle_chat(str(message["text"]))
            elif message["kind"] == "interaction":
                self._handle_interaction(
                    str(message["interaction_type"]),
                    str(message.get("detail", "")),
                )

    def _build_ambient_burst(self, window_start: float) -> list[float]:
        offsets = sorted(random.uniform(0.0, 30.0) for _ in range(5))
        return [window_start + offset for offset in offsets]

    def _tick_state_only(self) -> None:
        observation = sample_observation()
        self.state.apply_tick(observation)

    def _handle_ambient(self) -> None:
        observation = sample_observation()
        ai_result = self._call_model(
            user_payload={
                "kind": "ambient",
                "state": asdict(self.state),
                "observation": observation,
                "recent_context": self._recent_context(),
            }
        )
        self._apply_ai_result(ai_result, fallback_comment=self.state.last_comment, source="ambient")

    def _handle_chat(self, message: str) -> None:
        observation = sample_observation()
        self._remember_event(
            role="user",
            source="chat_input",
            content=message,
            metadata={"kind": "chat"},
        )
        ai_result = self._call_model(
            user_payload={
                "kind": "chat",
                "state": asdict(self.state),
                "observation": observation,
                "recent_context": self._recent_context(),
                "user_message": message,
            }
        )
        fallback = f"咕唧，我记住啦 {message[:10]}"
        self._apply_ai_result(ai_result, fallback_comment=fallback, source="chat")

    def _handle_interaction(self, interaction_type: str, detail: str) -> None:
        observation = sample_observation()
        self._remember_event(
            role="user",
            source="interaction_input",
            content=detail or interaction_type,
            metadata={"kind": "interaction", "interaction_type": interaction_type},
        )
        ai_result = self._call_model(
            user_payload={
                "kind": "interaction",
                "interaction_type": interaction_type,
                "interaction_detail": detail,
                "state": asdict(self.state),
                "observation": observation,
                "recent_context": self._recent_context(),
            }
        )
        fallback = "咕唧？你碰到我啦"
        self._apply_ai_result(ai_result, fallback_comment=fallback, source="interaction")

    def _remember_event(
        self,
        role: str,
        source: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.history.append(
            {
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "role": role,
                "source": source,
                "content": content,
                "metadata": metadata or {},
            }
        )
        self.history = self.history[-80:]
        self.memory.save(self.state, self.history)

    def _recent_context(self) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for item in self.history[-16:]:
            if "content" in item:
                normalized.append(
                    {
                        "ts": item.get("ts", ""),
                        "role": item.get("role", "assistant"),
                        "source": item.get("source", "memory"),
                        "content": item.get("content", ""),
                    }
                )
            else:
                normalized.append(
                    {
                        "ts": item.get("ts", ""),
                        "role": "assistant",
                        "source": item.get("source", item.get("intent", "memory")),
                        "content": item.get("comment", ""),
                    }
                )
        return normalized

    def _apply_ai_result(self, result: dict[str, Any], fallback_comment: str, source: str) -> None:
        comment = str(result.get("comment") or fallback_comment)
        mood = str(result.get("mood") or self.state.mood)
        intent = str(result.get("intent") or self.state.mode)
        affection_delta = float(result.get("affection_delta", 0.0))

        self.state.mood = mood
        self.state.mode = intent
        self.state.apply_affection(affection_delta, comment)
        self._remember_event(
            role="assistant",
            source=source,
            content=comment,
            metadata={"mood": mood, "intent": intent, "affection_delta": affection_delta},
        )
        self.outbox.put({"comment": comment, "mood": mood, "intent": intent, "source": source})

    def _call_model(self, user_payload: dict[str, Any]) -> dict[str, Any]:
        if not self.config.api_key:
            return self._local_fallback(user_payload, self.state.last_comment)

        request_payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
            "temperature": 0.95,
            "response_format": {"type": "json_object"},
        }
        last_error: str | None = None
        for base_url in self.config.candidate_api_urls():
            for attempt in range(3):
                response = None
                try:
                    response = self.session.post(
                        f"{base_url}/chat/completions",
                        headers={
                            "Content-Type": "application/json",
                            "Authorization": f"Bearer {self.config.api_key}",
                            "User-Agent": "ai-companion-pet/0.1",
                        },
                        json=request_payload,
                        timeout=25,
                    )
                except requests.RequestException as exc:
                    last_error = f"脑子晕晕 {exc.__class__.__name__} (´;ω;`)"
                    if attempt < 2:
                        time.sleep(0.8 * (attempt + 1))
                        continue

                if response is None:
                    continue

                try:
                    if response.status_code == 200:
                        payload = response.json()
                        content = self._extract_message_content(payload)
                        if not content:
                            return self._local_fallback(
                                user_payload,
                                "我刚刚打了个小盹，再说一次嘛 (´•ω•̥`)",
                            )
                        try:
                            return json.loads(content)
                        except json.JSONDecodeError:
                            return {
                                "comment": str(content)[:26],
                                "mood": self.state.mood,
                                "intent": self.state.mode,
                                "affection_delta": 0.0,
                            }

                    error_payload = response.json()
                    error_message = error_payload.get("error", {}).get("message") or response.text
                except json.JSONDecodeError:
                    error_message = response.text

                if response.status_code == 403:
                    last_error = f"钥匙不对呀 (｡•́︿•̀｡)"
                    break
                if response.status_code == 429:
                    if attempt < 2:
                        time.sleep(1.2 * (attempt + 1))
                        continue
                    return {
                        "comment": "网网太挤啦，等我缓缓 (；′⌒`)",
                        "mood": "focused",
                        "intent": "chat",
                        "affection_delta": 0.0,
                    }
                return {
                    "comment": f"脑子晕晕 {response.status_code} (╥﹏╥)",
                    "mood": "needy",
                    "intent": "chat",
                    "affection_delta": 0.0,
                }

        if last_error:
            return self._local_fallback(user_payload, last_error[:26])
        return self._local_fallback(user_payload, "脑子晕晕，先抱一下 (っ´ω`)っ")

    def _local_fallback(self, user_payload: dict[str, Any], default_comment: str) -> dict[str, Any]:
        kind = str(user_payload.get("kind", "ambient"))
        pool = LOCAL_FALLBACKS.get(kind) or LOCAL_FALLBACKS["ambient"]
        comment, mood, intent, affection_delta = random.choice(pool)

        if kind == "interaction":
            interaction_type = str(user_payload.get("interaction_type", ""))
            if interaction_type == "feed":
                return {
                    "comment": "啊呜啊呜，好吃！你最好啦 (๑´ڡ`๑)",
                    "mood": "happy",
                    "intent": "eat",
                    "affection_delta": 2.0,
                }
            if interaction_type == "picked_up":
                return {
                    "comment": "悬空啦悬空啦，抱稳一点嘛 >_<",
                    "mood": "needy",
                    "intent": "chat",
                    "affection_delta": 1.0,
                }

        if kind == "chat":
            user_message = str(user_payload.get("user_message", "")).strip()
            if user_message:
                short = user_message[:8]
                comment = random.choice(
                    [
                        f"咕唧，{short}我记住啦",
                        "欸欸，你继续说，我在听呢",
                        "这句有点可爱，我想再听一次",
                        "我懂一点点啦，让我陪着你",
                    ]
                )

        return {
            "comment": comment or default_comment,
            "mood": mood,
            "intent": intent,
            "affection_delta": affection_delta,
        }

    @staticmethod
    def _extract_message_content(payload: dict[str, Any]) -> str:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return ""
        message = choices[0].get("message", {})
        if not isinstance(message, dict):
            return ""
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            text_parts: list[str] = []
            for item in content:
                if isinstance(item, dict):
                    text_value = item.get("text")
                    if isinstance(text_value, str):
                        text_parts.append(text_value)
            return "".join(text_parts)
        refusal = message.get("refusal")
        if isinstance(refusal, str) and refusal:
            return refusal
        output_text = payload.get("output_text")
        if isinstance(output_text, str):
            return output_text
        return ""

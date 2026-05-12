from __future__ import annotations

import copy
import json
import os
import urllib.request
from typing import Any, Dict, List, Optional

from .config import LLMConfig


GLOBAL_HARDWARE_CONSTRAINTS_TEXT = """【全局硬件约束】:
1. 时钟与复位：默认使用统一的时钟信号 clk 和同步低有效复位信号 rst_n；如果用户需求或 design_profile 明确指定其它命名/极性，则以显式约束为准。
2. 接口协议：优先复用用户需求中的端口和协议；只有当需求或 design_profile 明确要求 streaming/backpressure 时，才引入 Valid/Ready 或 AXI4-Stream。
3. 综合纪律：严禁生成任何锁存器 (Latches)；严禁存在组合逻辑环路 (Combinational Loops)；if/case 语句必须完备。

"""


# Read-only global context appended to every LLM request.
# Keep this stable to avoid downstream drift.
BASE_GLOBAL_CONTEXT: Dict[str, Any] = {
    "system": "rtl-hardware-agent",
    "hardware_constraints": GLOBAL_HARDWARE_CONSTRAINTS_TEXT,
    "clock": {"name": "clk", "reset": {"name": "rst_n", "active_low": True, "sync": True}},
    "interconnect": {"preferred": [], "policy": "respect_user_ports"},
    "synthesis_discipline": {
        "no_latches": True,
        "no_combinational_loops": True,
        "if_case_must_be_complete": True,
        "sequential_assignment": "nonblocking_only",
    },
    "performance": {"preference": "respect_user_requirement"},
    "width_policy": {
        "handshake_width": 1,
        "default_payload_width": None,
        "top_level": {},
        "allowed_payload_widths": [],
        "forbid_unjustified_nonstandard_widths": False
    },
    "design_profile": None,
}


def build_global_context(
    design_profile: Optional[Dict[str, Any]] = None,
    *,
    device_kind: str = "generic_rtl",
    device_preset: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    context = copy.deepcopy(BASE_GLOBAL_CONTEXT)
    context["system"] = "rtl-hardware-agent"
    context["device_kind"] = device_kind
    context["device_preset"] = device_preset or {}
    if design_profile:
        context["design_profile"] = design_profile
        for key in ("clock", "interconnect", "performance", "width_policy"):
            value = design_profile.get(key)
            if isinstance(value, dict) and isinstance(context.get(key), dict):
                context[key].update(value)
    return context


GLOBAL_CONTEXT: Dict[str, Any] = build_global_context()


def _ensure_json_keyword(messages: List[Dict[str, str]]) -> List[Dict[str, str]]:
    has_json = any('json' in str(m.get('content', '')).lower() for m in messages)
    if has_json:
        return messages
    out = [dict(m) for m in messages]
    if out and out[0].get('role') == 'system':
        out[0]['content'] = (out[0].get('content') or '') + '\nYou must output in valid JSON format.'
    else:
        out.insert(0, {'role': 'system', 'content': 'You must output in valid JSON format.'})
    return out


class LLMClient:
    def __init__(self, config: LLMConfig) -> None:
        self.config = config

    def is_mock(self) -> bool:
        return self.config.provider.lower() == "mock" or not self.config.api_url

    def chat(self, messages: List[Dict[str, str]], *, require_json: bool = False) -> str:
        if require_json:
            messages = _ensure_json_keyword(messages)
        if self.is_mock():
            return ""
        return self._http_chat(messages, require_json=require_json)

    def _resolve_url(self) -> str:
        url = self.config.api_url.strip().rstrip("/")
        if url.endswith("/chat/completions"):
            return url
        if url.endswith("/v1"):
            return url + "/chat/completions"
        return url + "/v1/chat/completions"

    def _http_chat(self, messages: List[Dict[str, str]], *, require_json: bool) -> str:
        payload: Dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
        }
        if self.config.provider.lower() == "deepseek":
            # DeepSeek V4-Pro strongest reasoning mode.
            # Official API supports enabling thinking mode with this extra body
            # field and allows max_tokens up to 64K including reasoning content.
            payload["thinking"] = {"type": "enabled"}
            payload["max_tokens"] = 64000
        else:
            payload["temperature"] = self.config.temperature
        if require_json:
            payload["response_format"] = {"type": "json_object"}

        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self._resolve_url(), data=data, method="POST")
        if self.config.api_key:
            req.add_header("Authorization", f"Bearer {self.config.api_key}")
        req.add_header("Content-Type", "application/json")
        timeout_s = float(os.getenv("LLM_TIMEOUT_SECONDS", "900" if self.config.provider.lower() == "deepseek" else "60"))
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8")
        return _extract_text(raw)


def _extract_text(raw: str) -> str:
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    if "choices" in obj and obj["choices"]:
        choice = obj["choices"][0]
        if isinstance(choice, dict):
            message = choice.get("message")
            if isinstance(message, dict) and "content" in message:
                return str(message["content"])
            if "text" in choice:
                return str(choice["text"])
    for key in ("output_text", "text", "response"):
        if key in obj and isinstance(obj[key], str):
            return obj[key]
    return raw

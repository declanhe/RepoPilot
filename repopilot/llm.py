"""轻量 OpenAI 兼容 LLM 客户端（httpx 同步调用）。"""
from __future__ import annotations

import json
import re

import httpx

from . import config


class LLMError(RuntimeError):
    pass


class LLMClient:
    def __init__(self, base_url: str | None = None, api_key: str | None = None,
                 model: str | None = None, enabled: bool | None = None, timeout: float = 60.0):
        s = config.llm_settings()
        self.base_url = (base_url or s["base_url"]).rstrip("/")
        self.api_key = api_key or s["api_key"]
        self.model = model or s["model"]
        self.enabled = s["enabled"] if enabled is None else enabled
        if enabled is None and self.base_url and self.api_key and self.model:
            self.enabled = s["enabled"]
        self.timeout = timeout

    @property
    def available(self) -> bool:
        return bool(self.enabled and self.base_url and self.api_key and self.model)

    def chat(self, messages: list[dict], temperature: float = 0.2,
             timeout: float | None = None, max_tokens: int | None = None) -> str:
        if not self.available:
            raise LLMError("LLM 未配置或已关闭")
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        last_err: Exception | None = None
        for attempt in range(2):
            try:
                resp = httpx.post(url, headers=headers, json=payload,
                                  timeout=timeout or self.timeout)
                if resp.status_code >= 400:
                    raise LLMError(f"LLM 返回 {resp.status_code}: {resp.text[:200]}")
                data = resp.json()
                content = data["choices"][0]["message"].get("content") or ""
                return content.strip()
            except LLMError:
                raise
            except Exception as exc:  # 网络错误重试一次
                last_err = exc
                if attempt == 1:
                    break
        raise LLMError(f"LLM 调用失败: {last_err}")

    def chat_json(self, messages: list[dict], temperature: float = 0.0,
                  timeout: float | None = None) -> dict:
        text = self.chat(messages, temperature=temperature, timeout=timeout)
        return parse_json_object(text)


def parse_json_object(text: str) -> dict:
    """从模型输出中稳健地提取 JSON 对象。"""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(text[start:end + 1])
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    raise LLMError("无法解析模型返回的 JSON")

"""HTTP adapters using only the standard library (urllib). No SDKs.

They are optional: nothing in tests or the default demo needs them. Each one fails fast with a
clear message when its key or server is missing."""
from __future__ import annotations

import asyncio
import json
import os
import urllib.error
import urllib.request

from harness.models.base import Model, ModelError, ModelUnavailable

INSTRUCTION = ("Respond with a single JSON object only, no prose. It must satisfy the JSON Schema "
               "given under 'output_schema' in the input.")


def _post(url: str, headers: dict, body: dict, timeout: float = 60.0) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise ModelError(f"HTTP {e.code} from {url}: {detail}") from None
    except urllib.error.URLError as e:
        raise ModelUnavailable(f"cannot reach {url}: {e.reason}") from None


def _user_text(payload: dict) -> str:
    return INSTRUCTION + "\n\n" + json.dumps(payload, indent=2, default=str)


class OpenAIModel(Model):
    provider = "openai"

    def __init__(self, model_id: str, cfg: dict):
        super().__init__(model_id)
        self.key = os.environ.get(cfg["key_env"])
        if not self.key:
            raise ModelUnavailable(f"MODEL=openai needs {cfg['key_env']} in the environment. "
                                   "The default MODEL=mock needs no key.")
        self.url = cfg["url"]

    async def complete(self, role, system, payload):
        body = {"model": self.model_id,
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": _user_text(payload)}],
                "response_format": {"type": "json_object"}}
        data = await asyncio.to_thread(_post, self.url, {"authorization": f"Bearer {self.key}"}, body)
        return data["choices"][0]["message"]["content"]


class AnthropicModel(Model):
    """Messages API over raw HTTP. Model id defaults to claude-sonnet-5-5 (ANTHROPIC_MODEL overrides)."""
    provider = "anthropic"

    def __init__(self, model_id: str, cfg: dict):
        super().__init__(model_id)
        self.key = os.environ.get(cfg["key_env"])
        self.token = os.environ.get("ANTHROPIC_AUTH_TOKEN")
        if not (self.key or self.token):
            raise ModelUnavailable(f"MODEL=anthropic needs {cfg['key_env']} (or ANTHROPIC_AUTH_TOKEN) "
                                   "in the environment. The default MODEL=mock needs no key.")
        self.url = cfg["url"]

    async def complete(self, role, system, payload):
        headers = {"anthropic-version": "2023-06-01"}
        if self.key:
            headers["x-api-key"] = self.key
        else:
            headers["authorization"] = f"Bearer {self.token}"
        body = {"model": self.model_id, "max_tokens": 2048, "system": system,
                "messages": [{"role": "user", "content": _user_text(payload)}]}
        data = await asyncio.to_thread(_post, self.url, headers, body)
        if data.get("stop_reason") == "refusal":
            raise ModelError(f"model declined the request: {data.get('stop_details')}")
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")


class OllamaModel(Model):
    provider = "ollama"

    def __init__(self, model_id: str, cfg: dict):
        super().__init__(model_id)
        self.url = os.environ.get(cfg.get("url_env", ""), "") or cfg["url"]
        base = self.url.split("/api/")[0]
        try:
            urllib.request.urlopen(base + "/api/tags", timeout=2).read()
        except Exception:
            raise ModelUnavailable(f"MODEL=ollama needs an Ollama server at {base} "
                                   f"(run `ollama serve` and `ollama pull {model_id}`). "
                                   "The default MODEL=mock needs no server.") from None

    async def complete(self, role, system, payload):
        body = {"model": self.model_id, "stream": False, "format": "json",
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": _user_text(payload)}]}
        data = await asyncio.to_thread(_post, self.url, {}, body, 120.0)
        return data["message"]["content"]

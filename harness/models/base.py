from __future__ import annotations

import os

from harness.config import models as models_cfg

PROVIDERS = ("mock", "openai", "anthropic", "ollama")


class ModelError(Exception):
    """A call failed (network, HTTP error, refusal)."""


class ModelUnavailable(ModelError):
    """The provider cannot be used here (missing key, server not running)."""


class Model:
    provider = "base"

    def __init__(self, model_id: str):
        self.model_id = model_id

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model_id}"

    async def complete(self, role: str, system: str, payload: dict) -> str:  # pragma: no cover
        raise NotImplementedError


def _model_id(cfg: dict) -> str:
    env = cfg.get("model_id_env")
    return (os.environ.get(env) if env else None) or cfg["model_id"]


def get_model(provider: str | None = None, *, drift: bool = False) -> Model:
    cfg = models_cfg()
    provider = (provider or os.environ.get("MODEL") or cfg["default"]).strip().lower()
    if provider not in PROVIDERS:
        raise ModelUnavailable(f"unknown MODEL '{provider}'. Choose one of: {', '.join(PROVIDERS)}")
    pcfg = cfg["providers"][provider]
    if provider == "mock":
        from harness.models.mock import MockModel
        return MockModel(_model_id(pcfg), drift=drift)
    if provider == "openai":
        from harness.models.http import OpenAIModel
        return OpenAIModel(_model_id(pcfg), pcfg)
    if provider == "anthropic":
        from harness.models.http import AnthropicModel
        return AnthropicModel(_model_id(pcfg), pcfg)
    from harness.models.http import OllamaModel
    return OllamaModel(_model_id(pcfg), pcfg)


def get_verifier_model(decider_provider: str | None = None, *, drift: bool = False) -> Model:
    """The verifier may run on a different model (VERIFIER_MODEL or config/models.yaml)."""
    cfg = models_cfg()
    v = os.environ.get("VERIFIER_MODEL") or cfg.get("verifier") or "same"
    if v == "same":
        return get_model(decider_provider, drift=drift)
    return get_model(v, drift=drift)

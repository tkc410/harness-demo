"""Model adapters. Same prompts, same schema, any provider: MODEL=mock|openai|anthropic|ollama."""
from harness.models.base import Model, ModelError, ModelUnavailable, get_model  # noqa: F401

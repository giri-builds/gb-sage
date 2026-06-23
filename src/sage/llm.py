from __future__ import annotations

import os
import time
from abc import ABC, abstractmethod

import httpx

from sage.config import settings
from sage.obs import metrics
from sage.obs.otel import span

TEMPERATURE = 0.2
TOP_P = 0.9
MAX_TOKENS = 1024
LLM_TIMEOUT = int(os.environ.get("LLM_TIMEOUT", "60"))


class LLMProvider(ABC):
    name: str = "abstract"
    model: str = ""

    @abstractmethod
    def generate(self, messages: list[dict]) -> str: ...


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, base_url: str | None = None, model: str | None = None) -> None:
        self.base_url = (base_url or str(settings.ollama_base_url)).rstrip("/")
        self.model = model or settings.ollama_model

    def generate(self, messages: list[dict]) -> str:
        attrs = {"llm.provider": self.name, "llm.model": self.model}
        with span("rag.llm.generate", **attrs):
            t0 = time.monotonic()
            response = httpx.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": self.model,
                    "messages": messages,
                    "stream": False,
                    "options": {
                        "temperature": TEMPERATURE,
                        "top_p": TOP_P,
                        "num_predict": MAX_TOKENS,
                    },
                },
                timeout=LLM_TIMEOUT,
            )
            response.raise_for_status()
            payload = response.json()
            elapsed = time.monotonic() - t0

            metrics.llm_latency().record(
                elapsed, {"provider": self.name, "model": self.model}
            )
            in_tokens = int(payload.get("prompt_eval_count") or 0)
            out_tokens = int(payload.get("eval_count") or 0)
            if in_tokens:
                metrics.llm_tokens().add(
                    in_tokens,
                    {"provider": self.name, "model": self.model, "direction": "input"},
                )
            if out_tokens:
                metrics.llm_tokens().add(
                    out_tokens,
                    {"provider": self.name, "model": self.model, "direction": "output"},
                )
            return payload["message"]["content"]


PROVIDERS: dict[str, type[LLMProvider]] = {
    "ollama": OllamaProvider,
}


def get_llm_provider(name: str = "ollama") -> LLMProvider:
    cls = PROVIDERS.get(name)
    if not cls:
        raise ValueError(f"Unknown LLM provider: {name}. Options: {list(PROVIDERS)}")
    return cls()

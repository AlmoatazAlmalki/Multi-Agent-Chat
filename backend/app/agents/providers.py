"""AI provider clients with graceful degradation.

Design (honors docs/01-architecture.md provider-by-role mapping):
  * AnthropicProvider — REAL. Claude is the primary coder/QA provider. Streams via the official SDK.
  * OpenAIProvider / GeminiProvider — declared but NOT implemented. They report `available = False`
    so role resolution falls through to the next choice. Implementing them blind (no SDK docs, no key
    to test) would be guesswork; they are filled in when the user supplies those keys.
  * StubProvider — keyless deterministic fallback. Produces role-flavored text so the FULL pipeline
    (routing, agent->agent handoff, loop prevention, streaming bridge) is exercisable without any key.

Provider keys live ONLY here (worker/orchestrator env) — never in the frontend.
"""
from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator

from ..config import settings


class LLMProvider:
    name = "base"

    @property
    def available(self) -> bool:
        return False

    async def astream(self, system: str, messages: list[dict], *, role: str) -> AsyncIterator[str]:
        raise NotImplementedError
        yield  # pragma: no cover - makes this an async generator


class AnthropicProvider(LLMProvider):
    name = "claude"

    def __init__(self) -> None:
        self._key = settings.claude_api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self._client = None
        if self._key:
            from anthropic import AsyncAnthropic  # imported lazily so the package is optional

            self._client = AsyncAnthropic(api_key=self._key)

    @property
    def available(self) -> bool:
        return self._client is not None

    async def astream(self, system: str, messages: list[dict], *, role: str) -> AsyncIterator[str]:
        # Streaming + adaptive thinking per the Claude API guidance; text_stream yields only the
        # visible answer deltas (thinking is summarized/omitted, not streamed as text).
        async with self._client.messages.stream(
            model=settings.agent_model,
            max_tokens=settings.agent_max_tokens,
            system=system,
            messages=messages,
            thinking={"type": "adaptive"},
        ) as stream:
            async for text in stream.text_stream:
                yield text


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(self) -> None:
        self._key = settings.openai_api_key or os.environ.get("OPENAI_API_KEY", "")
        self._client = None
        if self._key:
            from openai import AsyncOpenAI  # lazy import so the package stays optional

            self._client = AsyncOpenAI(api_key=self._key)

    @property
    def available(self) -> bool:
        return self._client is not None

    async def astream(self, system: str, messages: list[dict], *, role: str) -> AsyncIterator[str]:
        # OpenAI takes the system prompt as the first message; our messages are already user/assistant.
        msgs = [{"role": "system", "content": system}, *messages]
        stream = await self._client.chat.completions.create(
            model=settings.openai_model, messages=msgs, stream=True
        )
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content


class _UnimplementedProvider(LLMProvider):
    """A configured-but-unwritten provider (Gemini). Never `available`, so resolution skips it."""

    def __init__(self, name: str, key: str) -> None:
        self.name = name
        self._has_key = bool(key)

    @property
    def available(self) -> bool:
        return False


class GeminiProvider(_UnimplementedProvider):
    def __init__(self) -> None:
        super().__init__("gemini", settings.gemini_api_key)


class StubProvider(LLMProvider):
    name = "stub"

    @property
    def available(self) -> bool:
        return True

    async def astream(self, system: str, messages: list[dict], *, role: str) -> AsyncIterator[str]:
        last_user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        snippet = (last_user or "").strip().splitlines()[0:1]
        snippet = snippet[0][:160] if snippet else "(no input)"
        if role == "qa":
            # Drivable verdict so both approval and rejection branches are testable without a key:
            # a user message containing "reject" forces a REJECT, otherwise APPROVE.
            wants_reject = any("reject" in (m.get("content") or "").lower() for m in messages if m["role"] == "user")
            text = (
                "Review: found a blocking bug in the core path — input is not validated.\nVerdict: REJECT — needs a fix."
                if wants_reject
                else "Review: core path looks correct; missing edge-case tests.\nVerdict: APPROVE with follow-ups."
            )
        else:
            text = _STUB_TEXT.get(role, "Acknowledged.").format(snippet=snippet)
        for chunk in _chunks(f"[stub:{role}] {text}", 28):
            await asyncio.sleep(0.02)
            yield chunk


_STUB_TEXT = {
    "manager": "Received your request: “{snippet}”. Routing it through the team — Planner first.",
    "planner": "Plan for “{snippet}”: 1) clarify scope, 2) outline modules, 3) define interfaces, "
    "4) hand to the Architect for design review.",
    "architect": "Design: a small layered service — API + worker + store. The plan is workable; "
    "tightening step 3's interface boundary. Handing to the Coder.",
    "coder": "Implementation sketch:\n```py\ndef handle(req):\n    return process(req)\n```\nWired the "
    "core path per the design. Handing to QA.",
    "qa": "Review: core path looks correct; missing edge-case tests. Verdict: APPROVE with follow-ups.",
}


def _chunks(text: str, size: int):
    for i in range(0, len(text), size):
        yield text[i : i + size]


# Ordered provider preference per role (docs/01-architecture.md). First `available` one wins;
# otherwise we fall through to the always-available stub.
ROLE_PREFERENCE: dict[str, list[str]] = {
    "manager": ["claude", "openai"],
    "coder": ["claude", "openai"],
    "qa": ["claude", "openai"],
    "architect": ["openai", "claude"],  # Architect runs on OpenAI (Claude fallback)
    "planner": ["claude", "openai"],  # gemini is unimplemented; OpenAI is the real fallback
}


def _build_registry() -> dict[str, LLMProvider]:
    return {
        "claude": AnthropicProvider(),
        "openai": OpenAIProvider(),
        "gemini": GeminiProvider(),
        "stub": StubProvider(),
    }


_REGISTRY: dict[str, LLMProvider] | None = None


def resolve_provider(role: str) -> LLMProvider:
    return resolve_providers(role)[0]


def resolve_providers(role: str) -> list[LLMProvider]:
    """Ordered available providers for a role, with the stub as an always-working last resort.

    The caller tries them in order, so a primary that authenticates but fails the actual call
    (e.g. an OpenAI project without model access) cleanly falls back to the next provider.
    """
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = _build_registry()
    out: list[LLMProvider] = []
    for name in ROLE_PREFERENCE.get(role, ["claude"]):
        provider = _REGISTRY.get(name)
        if provider is not None and provider.available:
            out.append(provider)
    out.append(_REGISTRY["stub"])
    return out

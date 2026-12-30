"""The two model roles: an author that writes the query and a reviewer that tries to break it."""

import json
from dataclasses import dataclass
from typing import Protocol

MODEL = "claude-opus-5-6"
MAX_TOKENS = 16000
# USD per million tokens (input, output), list prices on 2026-12-30. Haiku 5.5: prompts up to 100k tokens.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-6": (2.00, 10.00), "claude-opus-5-6": (4.00, 20.00)}
# Models that take the server-side fallback parameter.
FALLBACK_MODELS = {"claude-opus-5-6", "claude-sonnet-5-6"}


class BudgetExceeded(RuntimeError):
    """The next call could take the spend past the limit, so it is not made."""


class NoAnswer(RuntimeError):
    """The model stopped without a usable answer (refusal, token limit, ...). The call is still billed."""


@dataclass
class Meter:
    """Tokens and dollars spent so far. It refuses a call before it is made, never after."""

    limit_usd: float
    input_tokens: int = 0
    output_tokens: int = 0
    usd: float = 0.0

    def check(self, model: str, prompt_chars: int) -> None:
        # worst case: one token per character in, and every allowed token out
        worst = self.cost(model, prompt_chars, MAX_TOKENS)
        if self.usd + worst > self.limit_usd:
            raise BudgetExceeded(f"spent ${self.usd:.4f}; the next call could cost ${worst:.4f}, limit ${self.limit_usd:.2f}")

    def add(self, model: str, input_tokens: int, output_tokens: int) -> None:
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.usd += self.cost(model, input_tokens, output_tokens)

    @staticmethod
    def cost(model: str, input_tokens: int, output_tokens: int) -> float:
        price_in, price_out = PRICES[model]
        return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


class LLM(Protocol):
    def ask(self, system: str, prompt: str, schema: dict) -> dict: ...


class Claude:
    """Structured answers from the Claude API. Needs the `llm` extra and your own credentials."""

    def __init__(self, model: str = MODEL, meter: Meter | None = None, fallback: bool = True, client=None):
        if model not in PRICES:
            raise ValueError(f"no price for {model!r}; choose from {', '.join(PRICES)}")
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.model = model
        self.meter = meter
        self.fallback = fallback and model in FALLBACK_MODELS

    def ask(self, system: str, prompt: str, schema: dict) -> dict:
        request = {
            "model": self.model,
            "max_tokens": MAX_TOKENS,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
        }
        if self.meter:
            self.meter.check(self.model, len(system) + len(prompt) + len(json.dumps(schema)))
        if self.fallback:
            response = self.client.beta.messages.create(**request, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        else:
            response = self.client.messages.create(**request)
        if self.meter:
            # a fallback model may have answered; price it as the dearest one we know if it is not listed
            served = response.model if response.model in PRICES else MODEL
            self.meter.add(served, response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason != "end_turn":
            raise NoAnswer(f"no usable answer: {response.stop_reason}")
        return json.loads(next(b.text for b in response.content if b.type == "text"))


def _object(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


_STRINGS = {"type": "array", "items": {"type": "string"}}
AUTHOR_SCHEMA = _object({"sql": {"type": "string"}, "assumptions": _STRINGS})
REVIEW_SCHEMA = _object({"blockers": _STRINGS, "remarks": _STRINGS})

AUTHOR_SYSTEM = (
    "You write one DuckDB SELECT statement that answers the request on the given schema. "
    "Return the output columns exactly as named. List every assumption you had to make."
)
REVIEW_SYSTEM = (
    "You review a SQL query written by someone else against the request. Try to show that it is wrong: "
    "join fan-out, dropped rows, date boundaries, NULL handling, filters that are missing or too broad. "
    "A blocker is a concrete way the numbers come out wrong. Everything else is a remark. Do not rewrite the query."
)

"""The two model roles: an author that writes the query and a reviewer that tries to break it."""

import json
from typing import Protocol

MODEL = "claude-opus-5-6"


class LLM(Protocol):
    def ask(self, system: str, prompt: str, schema: dict) -> dict: ...


class Claude:
    """Structured answers from the Claude API. Needs the `llm` extra and your own credentials."""

    def __init__(self, model: str = MODEL):
        import anthropic

        self.client = anthropic.Anthropic()
        self.model = model

    def ask(self, system: str, prompt: str, schema: dict) -> dict:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason != "end_turn":
            raise RuntimeError(f"no usable answer: {response.stop_reason}")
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

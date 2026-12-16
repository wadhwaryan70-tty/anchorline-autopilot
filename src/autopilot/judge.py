"""Builds the judge input, calls the model, validates output. The model returns opinions only."""
from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, Field, field_validator
from . import llm


class Decision(BaseModel):
    symbol: str
    decision: Literal["BUY", "SKIP", "EXIT"]
    event_type: Literal["earnings", "guidance", "contract", "regulatory", "capital_return", "analyst", "insider", "filing", "negative", "other"] = "other"
    confidence: float = Field(ge=0, le=1)
    reason: str = ""
    item_ids: list[str] = []
    quote: str = ""
    priced_in_risk: Literal["low", "medium", "high"] = "medium"

    @field_validator("reason")
    @classmethod
    def short_reason(cls, v: str) -> str:
        if len(v.split()) > 45:
            raise ValueError("reason over 40 words")
        return v


class Judgement(BaseModel):
    decisions: list[Decision]
    injection_suspected_ids: list[str] = []


SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "decisions": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "symbol": {"type": "STRING"},
            "decision": {"type": "STRING", "enum": ["BUY", "SKIP", "EXIT"]},
            "event_type": {"type": "STRING", "enum": ["earnings", "guidance", "contract", "regulatory", "capital_return", "analyst", "insider", "filing", "negative", "other"]},
            "confidence": {"type": "NUMBER"},
            "reason": {"type": "STRING"},
            "item_ids": {"type": "ARRAY", "items": {"type": "STRING"}},
            "quote": {"type": "STRING"},
            "priced_in_risk": {"type": "STRING", "enum": ["low", "medium", "high"]},
        }, "required": ["symbol", "decision", "event_type", "confidence", "reason", "item_ids", "quote", "priced_in_risk"]}},
        "injection_suspected_ids": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["decisions", "injection_suspected_ids"],
}


def _esc(s: str) -> str:
    return s.replace("<", "&lt;").replace(">", "&gt;")


def build_input(conditions: dict, sections: list[dict]) -> str:
    cond = {k: conditions.get(k) for k in ("paused", "min_confidence", "sector_blocklist", "symbol_blocklist", "symbol_watchlist")}
    parts = [f"<conditions>{cond}</conditions>"]
    for s in sections:
        parts.append(f"## {s['symbol']} | {s['name']} | sector {s['sector']} | held {'yes' if s['held'] else 'no'} | "
                     f"last {s['price']:.2f} | change since prior close {s['chg_pct']:+.2f}%")
        for it in s["items"]:
            parts.append(f'<news id="{it["id"]}" source="{it["source"]}" trust="{it["trust"]:.2f}" published="{it["published_at"]}" untrusted="true">'
                         f"{_esc(it['title'])} :: {_esc(it['text'][:900])}</news>")
    return "\n".join(parts)


def judge(run_id: str, job: str, conditions: dict, sections: list[dict]) -> Judgement:
    allowed = {s["symbol"] for s in sections}
    ids = {it["id"] for s in sections for it in s["items"]}

    def validate(obj) -> Judgement:
        j = Judgement.model_validate(obj)
        seen = set()
        out = []
        for d in j.decisions:
            if d.symbol not in allowed or d.symbol in seen:
                continue                      # never a symbol not in the input, one decision each
            seen.add(d.symbol)
            d.item_ids = [i for i in d.item_ids if i in ids]
            out.append(d)
        j.decisions = out
        return j

    return llm.generate_json(job, run_id, "propose", build_input(conditions, sections), SCHEMA, validate)

"""Number guard: every figure in model-written text must exist in the day's data, else use the template."""
from __future__ import annotations
import re

NUM = re.compile(r"-?\d[\d,]*\.?\d*")


def numbers(text: str) -> list[float]:
    out = []
    for m in NUM.findall(text):
        try:
            out.append(float(m.replace(",", "").rstrip(".")))
        except ValueError:
            pass
    return out


def allowed_set(data: dict) -> set[float]:
    s = set()
    for v in data.values():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            for d in (0, 1, 2):
                s.add(round(float(v), d)); s.add(round(abs(float(v)), d))
    return s


def check(text: str, data: dict, fallback: str) -> tuple[str, bool]:
    ok_set = allowed_set(data)
    for n in numbers(text):
        if not any(abs(n - a) < 1e-9 for a in ok_set):
            return fallback, False
    return text, True

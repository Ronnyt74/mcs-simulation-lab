"""What a teammate last reported, so a repeated question gets "what's changed" instead of the full readout.

People at the bedside don't re-read every number when asked again a minute later: they say what moved
("MAP's come up from 80 to 84 since the norepi went on") or that it's about the same. Each teammate keeps
the values of their last report (per kind: bedside, circuit, vent) with the sim time it was given.
"""

from __future__ import annotations

from typing import Any

RECALL_WINDOW_S = 600.0  # after ten minutes a full readout is natural again


def ago(seconds: float) -> str:
    if seconds < 20:
        return "a few seconds ago"
    if seconds < 90:
        return "a minute ago"
    if seconds < 240:
        return "a couple of minutes ago"
    return "a few minutes ago"


SINCE = {"a few seconds ago": "in the last few seconds", "a minute ago": "over the last minute",
         "a couple of minutes ago": "over the last couple of minutes", "a few minutes ago": "over the last few minutes"}


def since(when: str) -> str:
    """'a minute ago' -> 'over the last minute' (for "MAP's up from 80 to 84 over the last minute")."""
    return SINCE[when]


def diff(prev: dict[str, Any] | None, cur: dict[str, Any], specs: tuple[tuple[str, str, float], ...], t: float) -> tuple[list[str], str] | None:
    """(changes, 'a minute ago') against the last report, or None when there is no recent report to compare to.

    specs: (key, spoken label, smallest change worth mentioning)."""
    if prev is None or t - prev["_t"] > RECALL_WINDOW_S or t < prev["_t"]:
        return None
    out = []
    for key, label, thresh in specs:
        a, b = prev.get(key), cur.get(key)
        if a is None or b is None or abs(b - a) < thresh:
            continue
        fmt = (lambda x: f"{x:.1f}") if isinstance(b, float) and abs(b) < 20 else (lambda x: f"{x:.0f}")
        out.append(f"{label}'s {'up' if b > a else 'down'} from {fmt(a)} to {fmt(b)}")
    return out, ago(t - prev["_t"])


def remember(memory: dict[str, dict[str, Any]] | None, kind: str, values: dict[str, Any], t: float) -> None:
    if memory is not None:
        memory[kind] = {**values, "_t": t}

"""Rolling window of a pump's displayed (beat-averaged) flow: what someone watching the console saw."""

from __future__ import annotations

from collections import deque

WINDOW_S = 12.0


class FlowWindow:
    """Lowest and highest displayed flow (L/min) over the last ``WINDOW_S`` seconds."""

    def __init__(self, span_s: float = WINDOW_S) -> None:
        self._span = span_s
        self._beats: deque[tuple[float, float]] = deque()  # (beat length s, flow L/min)
        self._total = 0.0

    def push(self, beat_s: float, flow_lpm: float) -> None:
        self._beats.append((beat_s, flow_lpm))
        self._total += beat_s
        while len(self._beats) > 1 and self._total - self._beats[0][0] >= self._span:
            self._total -= self._beats.popleft()[0]

    def clear(self) -> None:
        """Start again after a setting change, so the range never mixes two settings."""
        self._beats.clear()
        self._total = 0.0

    @property
    def low(self) -> float | None:
        return min((f for _, f in self._beats), default=None)

    @property
    def high(self) -> float | None:
        return max((f for _, f in self._beats), default=None)

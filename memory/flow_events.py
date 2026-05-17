"""
memory/flow_events.py

Thread-safe in-memory event store for real-time agent flow tracking.

Supports:
  - Live SSE streaming (one EventSource per browser tab)
  - Full replay of any past run (up to MAX_RUNS stored)

Usage
-----
Emit from any sync or async code::

    from memory.flow_events import flow_bus, current_run_id

    run_id = flow_bus.create_run(pnr="ABC123")
    current_run_id.set(run_id)
    flow_bus.emit(run_id, "agent_start", "log_agent", pnr="ABC123")
    flow_bus.emit(run_id, "agent_end",   "log_agent", status="success")

SSE endpoint drains new events via register_watcher / get_new_events.
"""

import threading
import time
import uuid
from collections import deque
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from typing import Optional

# ─── ContextVar lets sync tool wrappers find the current run without explicit
#     parameter threading.
current_run_id: ContextVar[Optional[str]] = ContextVar("current_run_id", default=None)

MAX_RUNS = 100  # keep last N runs in memory


# ─── Event model ──────────────────────────────────────────────────────────────

@dataclass
class FlowEvent:
    """A single step in an agent-flow execution."""

    run_id: str
    event: str          # run_start | agent_start | agent_end | run_complete | run_error
    agent: str          # orchestrator | log_agent | excel_agent | booking_agent | servicenow | system
    step: int
    pnr: Optional[str] = None
    message: str = ""
    status: str = "running"   # running | success | error
    duration_ms: Optional[int] = None
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)


# ─── Watcher handle ───────────────────────────────────────────────────────────

@dataclass
class _Watcher:
    """State for one SSE connection."""
    notify: threading.Event = field(default_factory=threading.Event)
    seen: int = 0          # index into _global_sequence


# ─── Event bus ────────────────────────────────────────────────────────────────

class FlowEventBus:
    """
    Central registry for all agent-flow events.

    Thread-safe via a single lock.  Sync code can call `emit()` directly;
    async FastAPI endpoints consume events via `register_watcher()` /
    `get_new_events()`.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # per-run storage
        self._runs: dict[str, list[FlowEvent]] = {}
        self._run_order: deque[str] = deque(maxlen=MAX_RUNS)
        self._run_meta: dict[str, dict] = {}          # run_id → {pnr, started_at}
        self._step_counters: dict[str, int] = {}
        # global ordered list for SSE delivery
        self._global_sequence: list[FlowEvent] = []
        # active SSE watchers
        self._watchers: list[_Watcher] = []

    # ── Run lifecycle ─────────────────────────────────────────────────────────

    def create_run(self, pnr: str) -> str:
        """Allocate a new run_id and return it."""
        run_id = str(uuid.uuid4())
        with self._lock:
            self._runs[run_id] = []
            self._run_order.append(run_id)
            self._step_counters[run_id] = 0
            self._run_meta[run_id] = {
                "pnr": pnr,
                "started_at": time.time(),
                "status": "running",
            }
        return run_id

    # ── Emit ──────────────────────────────────────────────────────────────────

    def emit(
        self,
        run_id: str,
        event: str,
        agent: str,
        message: str = "",
        status: str = "running",
        pnr: Optional[str] = None,
        duration_ms: Optional[int] = None,
    ) -> FlowEvent:
        """
        Record an event and wake up all SSE watchers.

        Can be called from sync or async contexts.
        """
        with self._lock:
            self._step_counters.setdefault(run_id, 0)
            self._step_counters[run_id] += 1
            ev = FlowEvent(
                run_id=run_id,
                event=event,
                agent=agent,
                step=self._step_counters[run_id],
                pnr=pnr,
                message=message,
                status=status,
                duration_ms=duration_ms,
            )
            self._runs.setdefault(run_id, []).append(ev)
            self._global_sequence.append(ev)
            # Update run-level status
            if status in ("success", "error"):
                if run_id in self._run_meta:
                    self._run_meta[run_id]["status"] = status
            # Wake watchers
            for w in self._watchers:
                w.notify.set()
        return ev

    # ── Query ─────────────────────────────────────────────────────────────────

    def get_run_events(self, run_id: str) -> list[dict]:
        """Return all events for a given run, serialised to dicts."""
        with self._lock:
            return [e.to_dict() for e in self._runs.get(run_id, [])]

    def list_runs(self) -> list[dict]:
        """
        Return summary info for all stored runs, newest first.
        Each entry: {run_id, pnr, started_at, status, event_count}
        """
        with self._lock:
            result = []
            for run_id in reversed(self._run_order):
                events = self._runs.get(run_id, [])
                meta = self._run_meta.get(run_id, {})
                result.append({
                    "run_id": run_id,
                    "pnr": meta.get("pnr", ""),
                    "started_at": meta.get("started_at", 0),
                    "status": meta.get("status", "running"),
                    "event_count": len(events),
                })
            return result

    # ── SSE helpers ───────────────────────────────────────────────────────────

    def register_watcher(self) -> _Watcher:
        """Create a watcher that starts from the current tail of events."""
        with self._lock:
            w = _Watcher(seen=len(self._global_sequence))
            self._watchers.append(w)
        return w

    def unregister_watcher(self, w: _Watcher) -> None:
        with self._lock:
            try:
                self._watchers.remove(w)
            except ValueError:
                pass

    def get_new_events(self, w: _Watcher) -> list[dict]:
        """
        Return all events emitted since the last call for this watcher.
        Resets the watcher's notify flag.
        """
        with self._lock:
            new = self._global_sequence[w.seen:]
            w.seen += len(new)
            result = [e.to_dict() for e in new]
        w.notify.clear()
        return result


# ─── Module-level singleton ───────────────────────────────────────────────────

flow_bus = FlowEventBus()

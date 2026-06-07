# Copyright (c) 2026 OptimAIze.
"""Thread-safe in-memory run store for autonomous agent jobs."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

RunState = Literal["pending", "running", "succeeded", "failed", "cancelled"]


@dataclass(frozen=True)
class RunStep:
    index: int
    timestamp: float
    thought: str
    tool: str
    args: dict[str, Any]
    observation: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Run:
    run_id: str
    prompt: str
    sandbox_id: str | None = None
    state: RunState = "pending"
    scripted: bool = False
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    steps: list[RunStep] = field(default_factory=list)
    final_output_path: str | None = None
    final_summary: str | None = None
    error: str | None = None
    cancel_requested: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "prompt": self.prompt,
            "sandbox_id": self.sandbox_id,
            "state": self.state,
            "scripted": self.scripted,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "steps": [s.to_dict() for s in self.steps],
            "final_output_path": self.final_output_path,
            "final_summary": self.final_summary,
            "error": self.error,
            "cancel_requested": self.cancel_requested,
        }


class RunStore:
    """In-memory job registry guarded by a lock."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._runs: dict[str, Run] = {}
        self._threads: dict[str, threading.Thread] = {}

    def create(self, prompt: str, *, scripted: bool = False) -> Run:
        run = Run(run_id=f"run_{uuid.uuid4().hex[:12]}", prompt=prompt, scripted=scripted)
        with self._lock:
            self._runs[run.run_id] = run
        return run

    def attach_thread(self, run_id: str, thread: threading.Thread) -> None:
        with self._lock:
            self._threads[run_id] = thread

    def get(self, run_id: str) -> Run:
        with self._lock:
            if run_id not in self._runs:
                raise KeyError(run_id)
            return self._runs[run_id]

    def list(self) -> list[Run]:
        with self._lock:
            return sorted(self._runs.values(), key=lambda r: r.created_at, reverse=True)

    def set_state(self, run_id: str, state: RunState, *, error: str | None = None) -> None:
        with self._lock:
            run = self.get(run_id)
            run.state = state
            run.error = error
            run.updated_at = time.time()

    def set_sandbox(self, run_id: str, sandbox_id: str) -> None:
        with self._lock:
            run = self.get(run_id)
            run.sandbox_id = sandbox_id
            run.updated_at = time.time()

    def add_step(self, run_id: str, thought: str, tool: str, args: dict[str, Any], observation: str) -> None:
        with self._lock:
            run = self.get(run_id)
            run.steps.append(RunStep(
                index=len(run.steps), timestamp=time.time(), thought=thought,
                tool=tool, args=args, observation=observation,
            ))
            run.updated_at = time.time()

    def finish(self, run_id: str, *, summary: str | None, output_path: str | None) -> None:
        with self._lock:
            run = self.get(run_id)
            run.final_summary = summary
            run.final_output_path = output_path
            run.state = "succeeded"
            run.updated_at = time.time()

    def cancel(self, run_id: str) -> None:
        with self._lock:
            run = self.get(run_id)
            run.cancel_requested = True
            if run.state in ("pending", "running"):
                run.state = "cancelled"
            run.updated_at = time.time()


_STORE: RunStore | None = None
_STORE_LOCK = threading.Lock()


def get_run_store() -> RunStore:
    global _STORE
    if _STORE is None:
        with _STORE_LOCK:
            if _STORE is None:
                _STORE = RunStore()
    return _STORE

import asyncio
import logging
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any, Protocol
from uuid import uuid4
from pydantic import Field
from app.contracts.base import Contract

class Event(Contract):
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    sequence: int
    run_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    event_type: str
    module_name: str | None = None
    stage: str | None = None
    severity: str = "INFO"
    message: str
    payload: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str

class EventBus(Protocol):
    def emit(self, run_id: str, event_type: str, message: str, **kwargs) -> Event: ...
    def replay(self, run_id: str, after: int = 0) -> list[Event]: ...

class InMemoryEventBus:
    def __init__(self, limit: int = 500):
        self.events: dict[str, deque[Event]] = defaultdict(lambda: deque(maxlen=limit))
        self.counters: dict[str, int] = defaultdict(int)
        self.conditions: dict[str, asyncio.Event] = defaultdict(asyncio.Event)
    def emit(self, run_id: str, event_type: str, message: str, **kwargs) -> Event:
        self.counters[run_id] += 1
        event = Event(sequence=self.counters[run_id], run_id=run_id, event_type=event_type, message=message, correlation_id=kwargs.pop("correlation_id", run_id), **kwargs)
        self.events[run_id].append(event)
        logging.getLogger("research.events").info(event.model_dump_json())
        self.conditions[run_id].set()
        return event
    def replay(self, run_id: str, after: int = 0) -> list[Event]:
        return [e for e in self.events[run_id] if e.sequence > after]

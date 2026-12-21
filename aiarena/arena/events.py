from collections.abc import Callable, Iterable
from datetime import UTC, datetime

from pydantic import Field, JsonValue

from aiarena.arena.contracts import Input


class Event(Input):
    seq: int = Field(ge=1)
    at: datetime
    kind: str
    data: dict[str, JsonValue]


class EventLog:
    def __init__(self, sink: Callable[[Event], None] | None = None):
        self._sink = sink
        self._sequence = 0

    def emit(self, kind: str, **data: JsonValue) -> None:
        event = Event(seq=self._sequence + 1, at=datetime.now(UTC), kind=kind, data=data)
        if self._sink:
            self._sink(event)
        self._sequence += 1


def replay(lines: Iterable[str]) -> list[Event]:
    events = []
    for index, line in enumerate(lines, start=1):
        event = Event.model_validate_json(line)
        if event.seq != index or (events and events[-1].kind == "match_finished"):
            raise ValueError("Invalid event order")
        events.append(event)
    if not events or events[0].kind != "match_started" or events[-1].kind != "match_finished":
        raise ValueError("Incomplete event log")
    return events

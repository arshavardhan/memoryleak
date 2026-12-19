"""Index of links between a run's events.

Relations come from recorded `Dependency` rows, plus two that are read off recorded data, never guessed:
- agent containment: a step and its agent's `agent_completed` share a recorded parent;
- derived memory links: a `memory_search` whose recorded results list a version written by a
  `memory_save` in this run consumed that save, even if the search failed to record the link.
  These are kept in `derived` so reports can say so."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable, Iterable
from uuid import UUID

from shared.models import Dependency, Event, EventType


class LinkIndex:
    def __init__(self, events: list[Event], deps: list[Dependency]) -> None:
        self.events = {e.event_id: e for e in events}
        self.parent: dict[UUID, UUID] = {}
        self.children: dict[UUID, list[UUID]] = defaultdict(list)
        self.producers: dict[UUID, list[UUID]] = defaultdict(list)
        self.consumers: dict[UUID, list[UUID]] = defaultdict(list)
        self.derived: set[tuple[UUID, UUID]] = set()  # (consumer, producer)
        for d in deps:
            if d.event_id not in self.events or d.depends_on_event_id not in self.events:
                continue  # a link to an unknown event is ignored, never repaired
            if d.kind == "parent":
                self.parent[d.event_id] = d.depends_on_event_id
                self.children[d.depends_on_event_id].append(d.event_id)
            else:
                self.producers[d.event_id].append(d.depends_on_event_id)
                self.consumers[d.depends_on_event_id].append(d.event_id)
        self._derive_memory_links(events)

    def _derive_memory_links(self, events: list[Event]) -> None:
        writer: dict[str, UUID] = {}
        for e in sorted(events, key=lambda x: x.sequence or 0):
            out = e.output_payload or {}
            if e.event_type is EventType.MEMORY_SAVE and out.get("version_id") and not e.metadata.get("unchanged"):
                writer[str(out["version_id"])] = e.event_id
        for e in events:
            if e.event_type is not EventType.MEMORY_SEARCH:
                continue
            for result in (e.output_payload or {}).get("results") or []:
                producer = writer.get(str(result.get("version_id"))) if isinstance(result, dict) else None
                if producer is not None and producer not in self.producers[e.event_id]:
                    self.producers[e.event_id].append(producer)
                    self.consumers[producer].append(e.event_id)
                    self.derived.add((e.event_id, producer))

    def seq(self, event_id: UUID) -> int:
        return self.events[event_id].sequence or 0

    def _sorted(self, ids: Iterable[UUID]) -> list[UUID]:
        return sorted(set(ids), key=self.seq)

    def agent_completed_of(self, agent_started: UUID) -> UUID | None:
        return next(
            (c for c in self.children.get(agent_started, []) if self.events[c].event_type is EventType.AGENT_COMPLETED),
            None,
        )

    def upstream(self, event_id: UUID) -> list[UUID]:
        """Parent, producers along `consumed`, and for an agent_completed the steps inside its agent."""
        out = list(self.producers.get(event_id, []))
        parent = self.parent.get(event_id)
        if parent is not None:
            out.append(parent)
            if self.events[event_id].event_type is EventType.AGENT_COMPLETED:
                out.extend(c for c in self.children.get(parent, []) if c != event_id)
        return self._sorted(out)

    def downstream(self, event_id: UUID) -> list[UUID]:
        """Exact inverse of `upstream`."""
        out = list(self.consumers.get(event_id, [])) + list(self.children.get(event_id, []))
        parent = self.parent.get(event_id)
        if parent is not None and self.events[event_id].event_type is not EventType.AGENT_COMPLETED:
            done = self.agent_completed_of(parent)
            if done is not None:
                out.append(done)
        return self._sorted(out)

    def reachable(self, start: UUID, step: Callable[[UUID], list[UUID]]) -> list[UUID]:
        seen = {start}
        queue = deque([start])
        while queue:
            for n in step(queue.popleft()):
                if n not in seen:
                    seen.add(n)
                    queue.append(n)
        return self._sorted(seen)

    def shortest_path(self, start: UUID, goal: UUID) -> list[UUID]:
        prev: dict[UUID, UUID | None] = {start: None}
        queue = deque([start])
        while queue:
            node = queue.popleft()
            if node == goal:
                path = [node]
                while (p := prev[path[-1]]) is not None:
                    path.append(p)
                return path[::-1]
            for n in self.downstream(node):
                if n not in prev:
                    prev[n] = node
                    queue.append(n)
        return []

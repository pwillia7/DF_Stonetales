"""
Data preparation for StoneTales
------------------------------

This module contains functions for transforming raw DF‑ST events into
timelines, grouping them into narrative arcs, computing interest
scores and summarising the results for prompting.  When dealing with
the massive event logs produced by Dwarf Fortress legends (the XML
export can exceed a gigabyte【315243103611851†L35-L44】), it is important to
condense and organise the data before handing it off to a large
language model.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from .dfst_client import Event

logger = logging.getLogger(__name__)


def build_timeline(events: Iterable[Event], bucket_size: int = 10) -> Dict[int, List[Event]]:
    """Group events into chronological buckets.

    The DF legends span thousands of years.  To structure a story, it
    helps to partition events into buckets of a fixed size (e.g. a
    decade or century).  This function examines the ``year`` attribute
    of each event and groups them into buckets such as 0–9, 10–19, etc.

    Parameters
    ----------
    events:
        Iterable of :class:`~stonetales.dfst_client.Event` instances.
    bucket_size:
        Number of years per bucket.  Defaults to 10 (decades).  For
        very long histories consider larger buckets such as 50 or 100.

    Returns
    -------
    Dict[int, List[Event]]
        A mapping from bucket starting year to a list of events in
        chronological order.
    """
    timeline: Dict[int, List[Event]] = defaultdict(list)
    for evt in events:
        year = None
        # Attempt to infer a year from multiple possible fields
        for fld in ("year", "start_year", "creation_year", "birth_year", "begin_year"):
            val = getattr(evt, fld, None)
            if val is not None:
                year = val
                break
        if year is None:
            continue  # skip events without a time reference
        bucket_start = int(year // bucket_size) * bucket_size
        timeline[bucket_start].append(evt)
    # Ensure each bucket is sorted
    for bucket in timeline:
        timeline[bucket].sort(key=lambda e: (e.year or 0, e.get("seconds", 0)))
    return dict(sorted(timeline.items()))


def score_event(event: Event) -> float:
    """Compute an interest score for an individual event.

    Narrative arcs benefit from highlighting the most remarkable
    happenings.  This heuristic assigns a numeric score to an event
    based on its ``type`` and certain keywords in its description.  A
    higher score indicates that the event is more noteworthy (e.g.
    artifact creations, megabeast slayings, sieges).  If the event
    lacks distinguishing features it receives a small default score.

    Parameters
    ----------
    event:
        Event to be scored.

    Returns
    -------
    float
        A non‑negative score representing the event's interest.
    """
    score = 0.1  # base score
    etype = (event.type or "").lower()
    desc = (event.description or "").lower()
    keywords = {
        "artifact": 5,
        "create_artifact": 5,
        "megabeast": 4,
        "forgotten beast": 4,
        "slay": 3,
        "siege": 3,
        "war": 2,
        "battle": 2,
        "curse": 2,
        "vampire": 2,
        "werewolf": 2,
        "site founded": 1,
        "site razed": 1,
        "alliance": 1,
        "betrayal": 1,
    }
    # Score based on type
    for key, weight in keywords.items():
        if key in etype or key in desc:
            score += weight
    return score


@dataclass
class ArcSummary:
    """Summary of a narrative arc for prompting.

    Attributes
    ----------
    title:
        Human readable title for the arc.
    events:
        List of events belonging to the arc.
    score:
        Total interest score of the arc.
    summary_points:
        Bullet point summaries of the arc, used to compose prompts.
    notables:
        A list of the highest scoring events with a short description.
    """

    title: str
    events: List[Event]
    score: float
    summary_points: List[str]
    notables: List[str]


def group_arcs(
    timeline: Dict[int, List[Event]],
    max_events_per_arc: int = 50,
    arc_bucket_size: int = 100,
) -> List[ArcSummary]:
    """Group a timeline into narrative arcs.

    This function takes a timeline (as produced by
    :func:`build_timeline`) and groups adjacent buckets into
    higher‑level arcs.  Each arc spans up to ``arc_bucket_size``
    years and contains at most ``max_events_per_arc`` events.  Within
    each arc, events are sorted and scored; the top few events are
    selected as ``notables`` and concise summaries are produced.

    Parameters
    ----------
    timeline:
        Mapping from bucket start year to events.
    max_events_per_arc:
        Maximum number of events to include in a single arc.  Excess
        events are truncated.
    arc_bucket_size:
        Number of years spanned by a single arc.  Defaults to 100.

    Returns
    -------
    List[ArcSummary]
        Ordered list of arc summaries.
    """
    arcs: List[ArcSummary] = []
    # Flatten timeline into a sorted list of (year, events)
    buckets = sorted(timeline.items())
    current_arc_events: List[Event] = []
    current_arc_start: Optional[int] = None
    for bucket_start, bucket_events in buckets:
        if current_arc_start is None:
            current_arc_start = bucket_start
        # If the bucket exceeds the arc span, flush current arc
        if bucket_start - current_arc_start >= arc_bucket_size:
            if current_arc_events:
                arcs.append(_summarise_arc(current_arc_start, current_arc_events, max_events_per_arc))
            current_arc_events = []
            current_arc_start = bucket_start
        current_arc_events.extend(bucket_events)
    # Flush remainder
    if current_arc_events:
        arcs.append(_summarise_arc(current_arc_start or 0, current_arc_events, max_events_per_arc))
    return arcs


def _summarise_arc(start_year: int, events: List[Event], max_events: int) -> ArcSummary:
    """Create an :class:`ArcSummary` for a given span of events.

    Internal helper used by :func:`group_arcs`.  It selects the most
    interesting events, creates a title and prepares summary points.
    """
    # Trim events if necessary
    events = sorted(events, key=lambda e: (e.year or 0, e.get("seconds", 0)))[:max_events]
    # Determine end year
    end_year = events[-1].year if events else start_year
    # Generate a human friendly title
    title = f"Years {start_year}–{end_year}"
    # Score events
    scored: List[Tuple[Event, float]] = [(e, score_event(e)) for e in events]
    total_score = sum(score for _, score in scored)
    # Determine notables: top 3 scored events
    top_events = sorted(scored, key=lambda tup: tup[1], reverse=True)[:5]
    notables: List[str] = []
    for event, sc in top_events:
        desc = event.description or event.get("title") or event.type or "event"
        notables.append(f"{event.year}: {desc} (score {sc:.1f})")
    # Create summary points: simple phrase summarising number and type of events
    # Group by type
    type_counts: Dict[str, int] = defaultdict(int)
    for event in events:
        type_counts[event.type or "unknown"] += 1
    summary_points = []
    for etype, count in sorted(type_counts.items(), key=lambda kv: kv[1], reverse=True):
        summary_points.append(f"{count} {etype.replace('_', ' ')} event(s)")
    return ArcSummary(
        title=title,
        events=events,
        score=total_score,
        summary_points=summary_points,
        notables=notables,
    )

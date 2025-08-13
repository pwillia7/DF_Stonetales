"""
Command line interface for StoneTales
------------------------------------

This module provides a simple CLI for generating stories from a
running DF‑Storyteller server.  The CLI can operate in both
interactive and non‑interactive modes.  When run without arguments it
will prompt the user to select a world, scope and entity, enter a
year range and choose a style.  Alternatively these values can be
passed via command line flags to enable non‑interactive operation.

If the required LLM credentials are not available the CLI falls back
to generating a skeleton story from the arc summaries.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional

from .dfst_client import DFStorytellerClient, Event
from .data_prep import build_timeline, group_arcs
from .llm.adapter import LiteLLMBackend, StoryLLMAdapter
from .compose.html import compose_html


def _pick(prompt: str, options: List[str]) -> int:
    """Prompt the user to pick an index from a list of options."""
    while True:
        print(prompt)
        for idx, option in enumerate(options):
            print(f"{idx + 1}. {option}")
        inp = input("Enter choice number: ").strip()
        try:
            choice = int(inp) - 1
            if 0 <= choice < len(options):
                return choice
        except ValueError:
            pass
        print("Invalid choice, please try again.")


def generate_story(
    api_url: str,
    scope: str,
    entity_id: Optional[int],
    world_id: Optional[int],
    start_year: Optional[int],
    end_year: Optional[int],
    style: str,
    output: str,
    with_images: bool = False,
    max_events_per_arc: int = 50,
) -> str:
    """Generate a story from the specified parameters.

    Returns the path to the generated HTML file.
    """
    client = DFStorytellerClient(api_url)
    # Determine world
    if world_id is None:
        worlds = client.list_worlds()
        if not worlds:
            raise RuntimeError("No worlds available on DF‑ST server")
        print("Available worlds:")
        choice = _pick("Choose a world:", [f"{w.name} (id {w.id})" for w in worlds])
        world = worlds[choice]
        world_id = world.id
    else:
        world = next((w for w in client.list_worlds() if w.id == world_id), None)
        if world is None:
            raise RuntimeError(f"World id {world_id} not found")
    # Determine entity
    if entity_id is None:
        entities = client.list_entities(scope, world_id=world_id)
        if not entities:
            raise RuntimeError(f"No entities found for scope '{scope}' in world {world_id}")
        choice = _pick(
            f"Choose a {scope[:-1]}:",
            [f"{e.name or 'unknown'} (id {e.id})" for e in entities],
        )
        entity = entities[choice]
        entity_id = entity.id
    else:
        entities = client.list_entities(scope, world_id=world_id)
        entity = next((e for e in entities if e.id == entity_id), None)
        if entity is None:
            raise RuntimeError(f"{scope[:-1].capitalize()} id {entity_id} not found")
    # Fetch events
    events: List[Event] = client.list_events(
        entity_type=scope[:-1],
        entity_id=entity_id,
        start_year=start_year,
        end_year=end_year,
        world_id=world_id,
    )
    if not events:
        print("Warning: no events returned for the specified parameters. The story may be empty.")
    # Build timeline and arcs
    timeline = build_timeline(events)
    arcs = group_arcs(timeline, max_events_per_arc=max_events_per_arc)
    # Prepare story input
    # Glossary definitions to help the LLM stay in world and avoid hallucination
    glossary = {
        "dwarf": "A short, sturdy creature fond of drink and industry.",
        "goblin": "A small, vicious humanoid creature often at war with dwarves.",
        "elf": "A tall, slender woodland creature with pointed ears and long life.",
        "artifact": "A unique and often magical object created by skilled craftsmen.",
        "siege": "A prolonged assault on a fortified place, often a fortress or town.",
        "necromancer": "One who practices dark magic to raise the dead.",
        "vampire": "An immortal creature that drinks the blood of the living.",
        "werewolf": "A person cursed to transform into a wolf or wolf‑like creature.",
        "lycanthrope": "Another term for a werewolf; a shapeshifter cursed to turn into a beast.",
    }
    story_input: Dict[str, Any] = {
        "world": {
            "id": world.id,
            "name": world.name,
            "creation_year": world.creation_year,
            "current_year": world.current_year,
        },
        "entity": {"id": entity_id, "name": entity.name},
        "period": {"start_year": start_year, "end_year": end_year},
        "arcs": [
            {
                "title": arc.title,
                "summary_points": arc.summary_points,
                "notables": arc.notables,
            }
            for arc in arcs
        ],
        "glossary": glossary,
    }
    # Attempt to call LLM backend
    story_text: str = ""
    try:
        adapter: StoryLLMAdapter = LiteLLMBackend()
        # If there are many arcs, summarise them hierarchically to reduce token load
        chunk_size = 5
        if len(arcs) > chunk_size:
            partial_summaries: List[str] = []
            for i in range(0, len(arcs), chunk_size):
                sub_arcs = arcs[i : i + chunk_size]
                part_input = dict(story_input)
                part_input["arcs"] = [
                    {
                        "title": a.title,
                        "summary_points": a.summary_points,
                        "notables": a.notables,
                    }
                    for a in sub_arcs
                ]
                try:
                    summary_text = adapter.generate_story(part_input, style=style)
                except Exception:
                    summary_text = "\n".join(
                        f"{a.title}: " + ", ".join(a.summary_points) for a in sub_arcs
                    )
                partial_summaries.append(summary_text)
            # Combine partial summaries into one final call
            final_input = dict(story_input)
            final_input.pop("arcs", None)
            final_input["sections"] = partial_summaries
            story_text = adapter.generate_story(final_input, style=style)
        else:
            story_text = adapter.generate_story(story_input, style=style)
    except EnvironmentError as exc:
        print(f"LLM backend not configured: {exc}\nFalling back to summary text.")
        parts = []
        for arc in arcs:
            parts.append(f"{arc.title}:\n" + "\n".join(f"- {pt}" for pt in arc.summary_points))
        story_text = "\n\n".join(parts)
    except Exception as exc:
        print(f"LLM error: {exc}\nFalling back to summary text.")
        parts = []
        for arc in arcs:
            parts.append(f"{arc.title}:\n" + "\n".join(f"- {pt}" for pt in arc.summary_points))
        story_text = "\n\n".join(parts)
    # Compose HTML
    filename = output or f"{scope}_{entity_id}_story.html"
    out_path = os.path.abspath(filename)
    compose_html(
        title=f"{entity.name} ({scope[:-1].capitalize()})",
        arcs=arcs,
        timeline=timeline,
        story_text=story_text,
        output_path=out_path,
        images=None,
    )
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a StoneTales story from DF‑ST data.")
    parser.add_argument("--api-url", dest="api_url", required=True, help="Base URL of the DF‑ST API (e.g. http://127.0.0.1:20350/api)")
    parser.add_argument("--scope", dest="scope", choices=["historical_figures", "sites", "regions", "civilizations"], help="Entity scope to tell a story about")
    parser.add_argument("--entity-id", dest="entity_id", type=int, help="Identifier of the entity (omit for interactive selection)")
    parser.add_argument("--world-id", dest="world_id", type=int, help="World identifier (omit for interactive selection)")
    parser.add_argument("--start-year", dest="start_year", type=int, help="Start year of the period (inclusive)")
    parser.add_argument("--end-year", dest="end_year", type=int, help="End year of the period (inclusive)")
    parser.add_argument("--style", dest="style", default="epic_saga", help="Name of the story style (e.g. epic_saga, sober_chronicle)")
    parser.add_argument("--output", dest="output", default="", help="Output HTML file path")
    parser.add_argument("--with-images", dest="with_images", action="store_true", help="Whether to include images (currently unused)")
    parser.add_argument("--max-events-per-arc", dest="max_events_per_arc", type=int, default=50, help="Maximum number of events to include per narrative arc")
    args = parser.parse_args()
    # Validate scope in interactive mode
    scope = args.scope
    if scope is None:
        scope_options = ["historical_figures", "sites", "regions", "civilizations"]
        idx = _pick("Choose a scope:", [s.replace('_', ' ').title() for s in scope_options])
        scope = scope_options[idx]
    try:
        output_path = generate_story(
            api_url=args.api_url,
            scope=scope,
            entity_id=args.entity_id,
            world_id=args.world_id,
            start_year=args.start_year,
            end_year=args.end_year,
            style=args.style,
            output=args.output,
            with_images=args.with_images,
            max_events_per_arc=args.max_events_per_arc,
        )
        print(f"Story written to {output_path}")
    except Exception as exc:
        print(f"Error generating story: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
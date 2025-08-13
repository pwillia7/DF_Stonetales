# StoneTales

StoneTales is an AI storyteller that generates richly formatted
narratives from a Dwarf Fortress world.  It talks to a running
DF‑Storyteller (DF‑ST) server, processes historical events into
timelines and arcs, scores their interest, prompts a large language
model and renders the result as a beautiful HTML document.

## Why StoneTales?

DF Storyteller exposes the vast history of Dwarf Fortress worlds via a
REST API.  Without DF‑ST you would have to parse the gigabyte‑sized
legends XML yourself【951300324866507†L25-L30】【315243103611851†L35-L44】.  StoneTales builds on top of DF‑ST: it
discovers the API schema at runtime, handles pagination and field
aliases, groups raw events into narrative arcs and summarises them
before invoking an LLM.  It uses the unified interface provided by
LiteLLM to call different providers through a consistent API【90502346154792†L39-L82】.

## Features

* **OpenAPI discovery** – fetch the running DF‑ST server's OpenAPI
  document to map available endpoints.
* **Robust client** – tolerate wrapper objects (`items`, `data`,
  `results`), multiple pagination schemes and field aliasing.
* **Timeline & arc grouping** – organise thousands of events into
  digestible eras, scored for interest based on keywords like
  artifact creation and sieges.
* **LLM abstraction** – generate stories via an OpenAI‑style chat API
  using environment variables to switch providers.  Falls back to a
  summary if no API key is configured.
* **HTML composition** – render the story into a standalone HTML file
  with a timeline chart and placeholders for illustrations.

## Installation

StoneTales is distributed as a Python package.  To install it in a
virtual environment clone the repository and install its dependencies:

```bash
pip install -r requirements.txt
```

At minimum you need `httpx`, `pydantic`, `jinja2` and `matplotlib`.
To enable LLM generation you need network access and a supported
provider API key (e.g. OpenAI).

## Usage

Run the CLI against a running DF‑ST server.  You can supply
parameters via flags or allow the program to prompt you interactively.

```bash
python -m stonetales.cli --api-url http://127.0.0.1:20350/api \
  --scope historical_figures --entity-id 123 --start-year 0 --end-year 500 \
  --style epic_saga --output my_story.html
```

If you omit `--entity-id` or `--scope` you will be prompted to choose
from the available options.  The program writes an HTML file
containing the final story, timeline chart and summaries.

### LLM configuration

The following environment variables control the LLM backend:

* `STONETALES_LLM_PROVIDER` – name of the provider (default `openai`).
* `STONETALES_LLM_MODEL` – model name (default `gpt-3.5-turbo`).
* `STONETALES_LLM_API_KEY` – API key (required for story generation).
* `STONETALES_LLM_API_BASE` – optional base URL (e.g. LiteLLM proxy).

If no API key is set the CLI will warn and produce a skeleton story
from the arc summaries.

## Directory Structure

The package is organised into modules:

* `dfst_client.py` – API client with OpenAPI discovery, listing and event
  retrieval.
* `models.py` – Pydantic models for worlds, entities and events.
* `data_prep.py` – timeline building, arc grouping and interest scoring.
* `llm/` – LLM abstraction and backend implementation.
* `compose/` – HTML document generator using Jinja2 and Matplotlib.
* `cli.py` – command line interface for interactive and batch use.
* `tests/` – unit tests using the built‑in `unittest` framework.

## Development

This project is designed for extensibility.  You can add new story
styles by creating additional prompt templates under
`stonetales/prompts/`, enhance the interest scoring function and plug
in alternative LLM providers via the adapter interface.

Pull requests are welcome!

## License

StoneTales is released under the GPL‑3.0 or later.  See `LICENSE` for
details.
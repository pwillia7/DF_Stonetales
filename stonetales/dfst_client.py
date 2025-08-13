"""
DF Storyteller client
---------------------

This module contains a resilient client for talking to a running
DF‑Storyteller (DF‑ST) server.  The client wraps HTTP requests,
discovers the live API schema, and provides high level methods for
listing worlds, entities and events.

DF‑ST is an application that parses Dwarf Fortress legends files and
makes the data available through a REST API.  According to the official
documentation, DF‑ST provides a uniform interface so other applications
do not need to parse the large XML legends files directly【951300324866507†L25-L30】.  The
server exposes endpoints such as ``/worlds_info``, ``/historical_figures``
and ``/historical_events`` as part of its OpenAPI specification【892829995534196†L24-L64】.  This
client dynamically discovers the live specification and gracefully
handles variations in field names, pagination and filtering.

Example usage::

    from stonetales.dfst_client import DFStorytellerClient
    client = DFStorytellerClient(api_url="http://127.0.0.1:20350/api")
    worlds = client.list_worlds()
    for world in worlds:
        print(world.name, world.creation_year, world.current_year)

The client will automatically fetch the OpenAPI document from the
running server and cache it in memory.  If fetching the OpenAPI
document fails, the client falls back to probing well known endpoints.

Note: this module depends on the ``httpx`` and ``pydantic`` packages,
which are available in the container environment.
"""

from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

import httpx
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class APIError(Exception):
    """Base exception raised when the DF‑ST API returns an error."""


class DFSTConfigurationError(APIError):
    """Raised when the client cannot determine required endpoints."""


class DFStorytellerClient:
    """High level client for the DF‑Storyteller API.

    Parameters
    ----------
    api_url:
        Base URL of the DF‑ST API.  This should include the ``/api``
        path printed when you start the DF‑ST server, e.g.
        ``http://127.0.0.1:20350/api``.  Trailing slashes are trimmed.
    timeout:
        Optional timeout for HTTP requests in seconds.

    The client attempts to fetch the server's OpenAPI specification at
    ``{api_url}/../docs/openapi.json`` on first use.  If that fails,
    it tries ``{api_url}/openapi.json``.  The spec is cached to avoid
    repeated network requests.  Endpoint discovery uses the spec when
    available, otherwise it falls back to default path guesses.
    """

    def __init__(self, api_url: str, timeout: float = 15.0) -> None:
        self.api_url = api_url.rstrip("/")  # normalise
        self._timeout = timeout
        # Avoid using environment proxies to prevent requiring optional socksio dependency
        self._client = httpx.Client(timeout=self._timeout, trust_env=False)
        # Prediscover endpoints for known entity types
        self._endpoints: Dict[str, str] = {}
        self._openapi = None

    # ------------------------------------------------------------------
    # OpenAPI discovery and caching
    #
    @property
    def openapi(self) -> Optional[Dict[str, Any]]:
        """Return the cached OpenAPI specification.

        Attempts to fetch the spec from the server if not already cached.
        Returns ``None`` if the spec cannot be obtained.  The first
        successful fetch is cached for subsequent calls.
        """
        if self._openapi is not None:
            return self._openapi
        candidates = [
            # Primary location: docs/openapi.json relative to api base
            os.path.join(self.api_url, "../docs/openapi.json"),
            # Secondary: openapi.json directly off the api base
            f"{self.api_url}/openapi.json",
            # Fallback: root docs path (common when api_url ends with '/api')
            f"{self.api_url.rstrip('/api')}/docs/openapi.json",
        ]
        for url in candidates:
            try:
                resp = self._client.get(url)
                if resp.status_code == 200 and resp.headers.get("content-type", "").startswith("application/json"):
                    self._openapi = resp.json()
                    logger.info("Fetched OpenAPI specification from %s", url)
                    break
            except Exception as exc:
                logger.debug("Failed to fetch OpenAPI from %s: %s", url, exc)
        return self._openapi

    def _discover_endpoint(self, key: str) -> str:
        """Discover the endpoint for a given entity key.

        Uses the OpenAPI specification if available to search for a path
        containing the key.  If discovery fails, returns a reasonable
        default guess by pluralising the key.

        Parameters
        ----------
        key: str
            An entity identifier such as ``worlds_info``, ``historical_figures``
            or ``sites``.

        Returns
        -------
        str
            The relative path for the endpoint, without the API base.
        """
        # Check cache first
        if key in self._endpoints:
            return self._endpoints[key]
        spec = self.openapi
        if spec and "paths" in spec:
            candidates: List[str] = []
            for path in spec["paths"].keys():
                p = path.lstrip("/")
                if key.lower() in p.lower():
                    candidates.append(p)
            if candidates:
                # Prefer paths without path parameters (no '{' character) for listing
                candidates.sort(key=lambda p: ("{" in p, len(p)))
                chosen = candidates[0]
                self._endpoints[key] = chosen
                return chosen
        # Fallback guess: use the key itself as the endpoint
        self._endpoints[key] = key
        return key

    # ------------------------------------------------------------------
    # Utility methods
    def _extract_items(self, data: Any) -> List[Dict[str, Any]]:
        """Extract a list of items from a DF‑ST response body.

        DF‑ST responses can be plain lists or wrapped in an object under
        keys such as ``items``, ``data`` or ``results``.  This helper
        attempts to locate the list and return it.
        """
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("items", "data", "results", "content"):  # try multiple wrappers
                if key in data and isinstance(data[key], list):
                    return data[key]
            # Some endpoints use a page wrapper with ``results`` key
            # inside ``content`` (OpenAPI spec uses ApiPage)
            if "content" in data and isinstance(data["content"], list):
                return data["content"]
        return []

    def _paginate(self, path: str, params: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
        """Iterate over pages of results from a DF‑ST endpoint.

        DF‑ST endpoints typically support one of two pagination schemes:
        ``page``/``per_page`` or ``limit``/``offset``.  This helper
        tries both sets of parameters.  If the server returns an empty
        list or a 204/404 response, pagination stops.
        """
        # Determine which scheme to try first
        schemes: List[Tuple[str, str]] = [("page", "per_page"), ("offset", "limit")]
        for scheme in schemes:
            page_param, size_param = scheme
            page = 0
            size = params.get(size_param, 100)
            while True:
                qp = params.copy()
                qp[page_param] = page
                qp[size_param] = size
                url = f"{self.api_url}/{path}"
                try:
                    resp = self._client.get(url, params=qp)
                except Exception as exc:
                    logger.warning("Error fetching %s: %s", url, exc)
                    break
                if resp.status_code == 204 or resp.status_code == 404:
                    # no more results
                    break
                if resp.status_code != 200:
                    logger.debug("Non‑200 response from %s: %s", url, resp.status_code)
                    break
                items = self._extract_items(resp.json())
                if not items:
                    break
                for item in items:
                    yield item
                # Increase page/offset
                page += 1
            # If we successfully yielded at least one item from this scheme,
            # we don't try the alternative scheme.
            if page > 0:
                return

    # ------------------------------------------------------------------
    # Public API methods
    def list_worlds(self) -> List['World']:
        """Return a list of worlds available on the server.

        The server exposes a ``/worlds_info`` endpoint which returns
        basic information about each imported world.  Each world is
        represented as a :class:`~stonetales.dfst_client.World` model.
        """
        path = self._discover_endpoint("worlds_info")
        worlds: List[World] = []
        for item in self._paginate(path, {}):
            try:
                # Use model_validate for Pydantic v2 compatibility
                try:
                    worlds.append(World.model_validate(item))
                except AttributeError:
                    worlds.append(World.parse_obj(item))
            except Exception as exc:
                logger.warning("Failed to parse world: %s", exc)
        return worlds

    def list_entities(
        self,
        scope: str,
        world_id: Optional[int] = None,
        page_size: int = 100,
    ) -> List['Entity']:
        """List entities of a given scope.

        Parameters
        ----------
        scope:
            One of ``historical_figures``, ``sites``, ``regions`` or
            ``civilizations``.  The scope is lowercased and pluralised
            internally.  If the server names the endpoint differently,
            it will be discovered via the OpenAPI spec.
        world_id:
            Optional world identifier.  When supplied, the client
            passes a query parameter to filter the results.  The exact
            name of the query parameter is determined heuristically
            (``world_id``, ``worldId``, ``worldId`` etc.).
        page_size:
            Number of items to request per page.  Larger values reduce
            the number of network round trips but may time out on slow
            servers.

        Returns
        -------
        List[Entity]
            A list of entity models appropriate for the scope.
        """
        key = scope.lower().rstrip("s") + "s"
        path = self._discover_endpoint(key)
        params: Dict[str, Any] = {"per_page": page_size}
        # Try filtering by world_id if provided
        if world_id is not None:
            for cand in ("world_id", "worldId", "worldid", "world", "worldId"):  # duplicates for common variants
                params[cand] = world_id
        results: List[Entity] = []
        for item in self._paginate(path, params):
            try:
                try:
                    results.append(Entity.model_validate(item))
                except AttributeError:
                    results.append(Entity.parse_obj(item))
            except Exception:
                logger.debug("Failed to parse entity: %s", item)
        return results

    def list_events(
        self,
        entity_type: str,
        entity_id: Optional[int] = None,
        start_year: Optional[int] = None,
        end_year: Optional[int] = None,
        world_id: Optional[int] = None,
        page_size: int = 200,
    ) -> List['Event']:
        """List historical events from the DF‑ST server.

        Parameters
        ----------
        entity_type:
            The scope of the events (``historical_figure``, ``site``,
            ``region``, ``civilization`` or ``world``).  The server
            may use different parameter names; this client tries
            common aliases.
        entity_id:
            The identifier of the entity whose events should be
            returned.  If omitted and ``entity_type`` is ``world``,
            events for the entire world are returned.
        start_year, end_year:
            Optional inclusive year range.  When provided, the client
            attempts to pass the range to the server using
            ``start_year``/``end_year`` query parameters.  If the
            server does not support filtering, the client filters
            client‑side.
        world_id:
            Optional world identifier.  Some servers require a
            ``world_id`` parameter to limit the query.
        page_size:
            Maximum number of events to fetch per page.

        Returns
        -------
        List[Event]
            A list of historical events sorted chronologically.
        """
        path = self._discover_endpoint("historical_events")
        params: Dict[str, Any] = {"per_page": page_size}
        # entity id filters: try multiple synonyms
        if entity_id is not None:
            aliases = [f"{entity_type}_id", f"{entity_type}Id", f"{entity_type}id", f"{entity_type}_Id"]
            if entity_type == "historical_figure":
                aliases += ["hf_id", "historical_figure_id"]
            for alias in aliases:
                params[alias] = entity_id
        # year range filters
        if start_year is not None:
            params.update({"start_year": start_year, "from_year": start_year, "min_year": start_year})
        if end_year is not None:
            params.update({"end_year": end_year, "to_year": end_year, "max_year": end_year})
        # world id filter
        if world_id is not None:
            for cand in ("world_id", "worldId", "worldid"):
                params[cand] = world_id
        events: List[Event] = []
        # Use pagination; fallback to client‑side filtering if server does not support it
        for item in self._paginate(path, params):
            try:
                try:
                    event = Event.model_validate(item)
                except AttributeError:
                    event = Event.parse_obj(item)
                events.append(event)
            except Exception:
                logger.debug("Failed to parse event: %s", item)
        # Sort by year/seconds if present
        def sort_key(evt: Event) -> Tuple[int, int]:
            year = evt.year or evt.get("year") or evt.get("start_year") or 0
            secs = evt.get("seconds", 0)
            try:
                return (int(year), int(secs))
            except Exception:
                return (0, 0)

        events.sort(key=sort_key)
        # Apply client‑side year filtering if needed
        if start_year is not None or end_year is not None:
            filtered: List[Event] = []
            for evt in events:
                y = None
                # unify year fields
                for fld in ("year", "start_year", "creation_year", "birth_year"):
                    if getattr(evt, fld, None) is not None:
                        y = getattr(evt, fld)
                        break
                if y is None:
                    filtered.append(evt)
                    continue
                if start_year is not None and y < start_year:
                    continue
                if end_year is not None and y > end_year:
                    continue
                filtered.append(evt)
            events = filtered
        return events


# ----------------------------------------------------------------------
# Pydantic models

class BaseEntity(BaseModel):
    """Common base class for DF‑ST entities.

    DF‑ST payloads can include many additional fields beyond the core
    identifiers and names.  Unknown fields are stored in the
    ``extra_fields`` attribute for later inspection.
    """

    id: Optional[int] = None
    name: Optional[str] = None
    extra_fields: Dict[str, Any] = Field(default_factory=dict)

    class Config:
        allow_population_by_field_name = True
        extra = "allow"

    def __init__(self, **data: Any) -> None:
        extra: Dict[str, Any] = {}
        for k in list(data.keys()):
            if k not in self.__fields__:
                extra[k] = data.pop(k)
        super().__init__(**data)
        self.extra_fields = extra

    def get(self, key: str, default: Any = None) -> Any:
        """Return attribute or extra field value with fallback."""
        return getattr(self, key, self.extra_fields.get(key, default))


class World(BaseEntity):
    """Model representing a Dwarf Fortress world.

    A world has a ``creation_year`` and ``current_year`` which may be
    named differently in various DF‑ST versions.  This model aliases
    common names into canonical properties.
    """

    creation_year: Optional[int] = Field(None, alias="world_creation_year")
    current_year: Optional[int] = Field(None, alias="world_current_year")

    class Config:
        allow_population_by_field_name = True
        extra = "allow"

    def __init__(self, **data: Any) -> None:
        # Map common alternate field names
        aliases = {
            "creation_year": "creation_year",
            "world_creation_year": "creation_year",
            "start_year": "creation_year",
            "current_year": "current_year",
            "world_current_year": "current_year",
            "end_year": "current_year",
        }
        remapped: Dict[str, Any] = {}
        for k, v in data.items():
            if k in aliases:
                remapped[aliases[k]] = v
            else:
                remapped[k] = v
        super().__init__(**remapped)


class Entity(BaseEntity):
    """Generic entity representing a historical figure, site, region or civilization."""

    # Additional fields may be present and stored in ``extra_fields``
    pass


class Event(BaseEntity):
    """Model representing a historical event.

    Since historical events vary widely in shape, this model is kept
    flexible.  Core fields such as ``year`` and ``type`` are exposed
    as attributes when present; unknown fields are stored in
    ``extra_fields``.  For convenience this model behaves like a
    mapping via the :meth:`get` method.
    """

    year: Optional[int] = None
    type: Optional[str] = None
    description: Optional[str] = None

    class Config:
        allow_population_by_field_name = True
        extra = "allow"

    def __init__(self, **data: Any) -> None:
        # Normalize common aliases
        aliases = {
            "year": "year",
            "event_year": "year",
            "start_year": "year",
            "event_type": "type",
            "kind": "type",
            "summary": "description",
            "detail": "description",
        }
        remapped: Dict[str, Any] = {}
        for k, v in data.items():
            if k in aliases:
                remapped[aliases[k]] = v
            else:
                remapped[k] = v
        super().__init__(**remapped)

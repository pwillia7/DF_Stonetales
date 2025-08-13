import json
import unittest
from types import SimpleNamespace
from typing import Any, Dict, Optional

from stonetales.dfst_client import DFStorytellerClient, World, Entity, Event


class DummyResponse:
    """A minimal response object to simulate httpx.Response for tests."""
    def __init__(self, status_code: int, json_data: Any, headers: Optional[Dict[str, str]] = None):
        self.status_code = status_code
        self._json_data = json_data
        self.headers = headers or {"content-type": "application/json"}

    def json(self) -> Any:
        return self._json_data

    def raise_for_status(self) -> None:
        if not (200 <= self.status_code < 300):
            raise Exception(f"HTTP {self.status_code}")


class DFSTClientTestCase(unittest.TestCase):
    def test_list_worlds_parses_results(self):
        # Arrange: patch httpx.Client.get to return a small world list
        client = DFStorytellerClient(api_url="http://example.com/api")
        def fake_get(url, params=None):
            # Return openapi spec on first call, list of worlds on second
            if url.endswith("openapi.json"):
                return DummyResponse(404, {})
            if url.endswith("worlds_info"):
                data = {"items": [{"id": 1, "name": "TestWorld", "creation_year": 1, "current_year": 100}]}
                return DummyResponse(200, data)
            return DummyResponse(404, {})
        client._client.get = fake_get  # type: ignore
        # Act
        worlds = client.list_worlds()
        # Assert
        self.assertEqual(len(worlds), 1)
        self.assertIsInstance(worlds[0], World)
        self.assertEqual(worlds[0].name, "TestWorld")
        self.assertEqual(worlds[0].creation_year, 1)
        self.assertEqual(worlds[0].current_year, 100)

    def test_event_sorting_and_year_filter(self):
        client = DFStorytellerClient(api_url="http://example.com/api")
        def fake_get(url, params=None):
            # Only handle historical_events path
            if "historical_events" in url:
                # Provide some events out of order
                events = [
                    {"id": 1, "year": 100, "type": "battle", "description": "A battle occurs"},
                    {"id": 2, "year": 50, "type": "birth", "description": "A figure is born"},
                    {"id": 3, "year": 150, "type": "death", "description": "A figure dies"},
                ]
                return DummyResponse(200, {"items": events})
            return DummyResponse(404, {})
        client._client.get = fake_get  # type: ignore
        events = client.list_events(entity_type="historical_figure", entity_id=1, start_year=60, end_year=120)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].year, 100)
        self.assertEqual(events[0].type, "battle")


if __name__ == "__main__":
    unittest.main()
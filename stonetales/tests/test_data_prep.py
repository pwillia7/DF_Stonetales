import unittest

from stonetales.dfst_client import Event
from stonetales.data_prep import build_timeline, group_arcs, score_event


class DataPrepTestCase(unittest.TestCase):
    def test_build_timeline_groups_by_bucket(self):
        events = [
            Event(id=1, year=5, type="birth"),
            Event(id=2, year=15, type="battle"),
            Event(id=3, year=25, type="artifact creation"),
        ]
        timeline = build_timeline(events, bucket_size=10)
        self.assertEqual(sorted(timeline.keys()), [0, 10, 20])
        self.assertEqual(len(timeline[0]), 1)
        self.assertEqual(len(timeline[10]), 1)
        self.assertEqual(len(timeline[20]), 1)

    def test_score_event_heavier_for_keywords(self):
        plain = Event(id=1, year=1, type="death", description="A person dies")
        battle = Event(id=2, year=1, type="battle", description="A great battle")
        artifact = Event(id=3, year=1, type="create_artifact", description="An artifact is forged")
        self.assertTrue(score_event(artifact) > score_event(battle) > score_event(plain))

    def test_group_arcs_creates_summaries(self):
        # Create events spanning 100 years
        events = [Event(id=i, year=i, type="unknown") for i in range(0, 100, 10)]
        timeline = build_timeline(events, bucket_size=10)
        arcs = group_arcs(timeline, max_events_per_arc=10, arc_bucket_size=50)
        # Expect two arcs: 0–40 and 50–90
        self.assertEqual(len(arcs), 2)
        self.assertTrue(arcs[0].title.startswith("Years 0"))
        self.assertTrue(arcs[1].title.startswith("Years 50"))


if __name__ == "__main__":
    unittest.main()
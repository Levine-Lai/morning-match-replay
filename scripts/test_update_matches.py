from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import update_matches as updater


class RefreshTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        output = patch.object(updater, "OUTPUT", Path(directory.name) / "matches.js")
        output.start()
        self.addCleanup(output.stop)
        self.kickoff = datetime(2026, 12, 21, 0, 30, tzinfo=updater.BEIJING)
        self.end = self.kickoff + timedelta(hours=2)
        self.fixture = self.make_fixture()

    def make_fixture(self, match_id="120000584131"):
        return {
            "mgdbId": match_id,
            "matchStatus": "0",
            "matchStartTime": int(self.kickoff.timestamp() * 1000),
            "endTime": int(self.end.timestamp() * 1000),
            "roundId": "16",
            "seasonName": "2026/2027",
            "confrontTeams": [
                {"name": "阿森纳", "isHome": "1", "score": 3},
                {"name": "曼联", "isHome": "0", "score": 1},
            ],
        }

    def refresh(self, now, fixtures, reviews, earlier_error=None):
        def source(anchor, direction):
            if direction == "default":
                return {"20261221": fixtures}
            if earlier_error:
                raise earlier_error
            return {}

        def review(path):
            match_id = path.split("/")[-3]
            videos = reviews[match_id]
            if isinstance(videos, Exception):
                raise videos
            return {"replayList": videos}

        with patch.object(updater, "schedule", side_effect=source), patch.object(updater, "fetch", side_effect=review) as fetch:
            updater.update(now)
        return updater.previous_snapshot()["matches"], fetch.call_count

    def test_live_fixture_appears_after_completion_and_links_arrive_separately(self):
        match_id = self.fixture["mgdbId"]
        for status, now in (("0", self.kickoff - timedelta(minutes=1)), ("1", self.end + timedelta(minutes=1))):
            with self.subTest(status=status):
                self.fixture["matchStatus"] = status
                self.assertEqual(self.refresh(now, [self.fixture], {}), ([], 0))

        self.fixture["matchStatus"] = "2"
        matches, calls = self.refresh(self.end, [self.fixture], {match_id: []})
        self.assertEqual(calls, 1)
        self.assertEqual([match["id"] for match in matches], [match_id])
        self.assertIsNone(matches[0]["replay"])
        self.assertIsNone(matches[0]["highlights"])

        highlight = {"pID": "123", "name": "全场集锦", "duration": "05:14"}
        matches, _ = self.refresh(self.end + timedelta(minutes=30), [self.fixture], {match_id: [highlight]})
        self.assertEqual(matches[0]["highlights"]["id"], "123")
        self.assertIsNone(matches[0]["replay"])

        replay = {"pID": "456", "name": "全场回放", "duration": "02:07:24"}
        matches, _ = self.refresh(self.end + timedelta(hours=1), [self.fixture], {match_id: [highlight, replay]})
        self.assertEqual(matches[0]["replay"]["id"], "456")
        self.assertEqual(matches[0]["home"], {"name": "阿森纳", "crest": ""})
        self.assertNotIn("score", updater.OUTPUT.read_text(encoding="utf-8"))

    def test_unavailable_review_and_history_keep_other_links_publishable(self):
        self.fixture["matchStatus"] = "2"
        match_id = self.fixture["mgdbId"]
        other = self.make_fixture("120000584129")
        other["matchStatus"] = "2"
        highlight = {"pID": "789", "name": "全场集锦", "duration": "06:30"}
        unavailable = HTTPError("https://example.com", 404, "Not found", None, None)
        matches, _ = self.refresh(self.end, [self.fixture, other], {
            match_id: unavailable,
            other["mgdbId"]: [highlight],
        }, earlier_error=TimeoutError("Source timed out"))
        self.assertEqual(len(matches), 2)
        self.assertIsNone(matches[0]["highlights"])
        self.assertEqual(matches[1]["highlights"]["id"], "789")

        matches, _ = self.refresh(self.end + timedelta(minutes=30), [self.fixture, other], {
            match_id: [highlight],
            other["mgdbId"]: unavailable,
        })
        self.assertTrue(all(match["highlights"]["id"] == "789" for match in matches))

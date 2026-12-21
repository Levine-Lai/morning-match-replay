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

    def refresh(self, now, fixtures, reviews, earlier_error=None, pages=None, full_season=False):
        pages = pages or {}

        def source(anchor, direction):
            if direction == "default":
                return {"20261221": fixtures}
            if direction == "up" and earlier_error:
                raise earlier_error
            return pages.get((anchor, direction), {})

        def review(path):
            match_id = path.split("/")[-3]
            videos = reviews[match_id]
            if isinstance(videos, Exception):
                raise videos
            return videos if isinstance(videos, dict) else {"replayList": videos}

        with patch.object(updater, "schedule", side_effect=source), patch.object(updater, "fetch", side_effect=review) as fetch:
            updater.update(now, full_season=full_season)
        return updater.previous_snapshot()["matches"], fetch.call_count

    def test_live_fixture_appears_after_completion_and_links_arrive_separately(self):
        match_id = self.fixture["mgdbId"]
        for status, now in (("0", self.kickoff - timedelta(minutes=1)), ("1", self.end + timedelta(minutes=1))):
            with self.subTest(status=status):
                self.fixture["matchStatus"] = status
                matches, calls = self.refresh(now, [self.fixture], {match_id: []})
                self.assertEqual(calls, int(status == "1"))
                self.assertEqual([match["completed"] for match in matches], [False])

        self.fixture["matchStatus"] = "2"
        matches, calls = self.refresh(self.end, [self.fixture], {match_id: []})
        self.assertEqual(calls, 1)
        self.assertEqual([match["id"] for match in matches], [match_id])
        self.assertTrue(matches[0]["completed"])
        self.assertIsNone(matches[0]["replay"])
        self.assertIsNone(matches[0]["highlights"])

        highlight = {"pID": "123", "name": "全场集锦", "duration": "05:14"}
        partial = {"pID": "124", "name": "全场回放", "duration": "00:57:04"}
        matches, _ = self.refresh(self.end + timedelta(minutes=30), [self.fixture], {match_id: [highlight, partial]})
        self.assertEqual(matches[0]["highlights"]["id"], "123")
        self.assertIsNone(matches[0]["replay"])

        replay = {"pID": "456", "name": "全场回放", "duration": "02:07:24"}
        matches, _ = self.refresh(self.end + timedelta(hours=1), [self.fixture], {match_id: [highlight, replay]})
        self.assertEqual(matches[0]["replay"]["id"], "456")
        self.assertEqual(matches[0]["home"], {"name": "阿森纳", "crest": ""})
        self.assertNotIn("score", updater.OUTPUT.read_text(encoding="utf-8"))

    def test_delayed_schedule_uses_matching_finished_review_and_retries_for_replay(self):
        match_id = self.fixture["mgdbId"]
        now = self.end + timedelta(hours=1)
        highlight = {"pID": "123", "name": "全场集锦", "duration": "07:05"}
        review = {"matchStartTime": self.fixture["matchStartTime"], "replayList": [highlight]}
        for bad_review in (
            {**review, "matchStartTime": 0, "endTime": self.fixture["endTime"]},
            {**review, "endTime": int((now + timedelta(minutes=1)).timestamp() * 1000)},
            {**review, "endTime": self.fixture["endTime"], "replayList": []},
        ):
            with self.subTest(review=bad_review):
                matches, _ = self.refresh(now, [self.fixture], {match_id: bad_review})
                self.assertFalse(matches[0]["completed"])
                self.assertIsNone(matches[0]["highlights"])

        review["endTime"] = self.fixture["endTime"]
        matches, _ = self.refresh(now, [self.fixture], {match_id: review})
        self.assertTrue(matches[0]["completed"])
        self.assertEqual(matches[0]["highlights"]["id"], "123")

        replay = {"pID": "456", "name": "全场回放", "duration": "02:07:24"}
        review["replayList"] = [replay]
        matches, _ = self.refresh(now + timedelta(minutes=15), [self.fixture], {match_id: review})
        self.assertEqual(matches[0]["replay"]["id"], "456")
        self.assertEqual(matches[0]["highlights"]["id"], "123")

    def test_unavailable_review_and_history_keep_other_links_publishable(self):
        match_id = self.fixture["mgdbId"]
        other = self.make_fixture("120000584129")
        self.refresh(self.kickoff, [self.fixture, other], {})
        self.fixture["matchStatus"] = "2"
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

    def test_backfill_and_later_refresh_preserve_all_rounds(self):
        first = self.make_fixture("100")
        first_kickoff = self.kickoff.replace(month=8, day=21)
        first.update(
            matchStatus="2",
            roundId="1",
            matchStartTime=int(first_kickoff.timestamp() * 1000),
            endTime=int((first_kickoff + timedelta(hours=2)).timestamp() * 1000),
        )
        final = self.make_fixture("380")
        final_kickoff = self.kickoff.replace(year=2027, month=5, day=30)
        final.update(
            roundId="38",
            matchStartTime=int(final_kickoff.timestamp() * 1000),
            endTime=int((final_kickoff + timedelta(hours=2)).timestamp() * 1000),
        )
        pages = {
            ("20261221", "up"): {"20260821": [first]},
            ("20261221", "down"): {"20270530": [final]},
        }
        replay = {"pID": "456", "name": "全场回放", "duration": "02:07:24"}
        matches, calls = self.refresh(self.kickoff, [self.fixture], {"100": [replay]}, pages=pages, full_season=True)
        self.assertEqual([match["round"] for match in matches], [38, 16, 1])
        self.assertEqual(calls, 1)
        self.assertEqual(matches[-1]["replay"]["id"], "456")
        self.assertFalse(matches[0]["completed"])

        self.fixture["matchStatus"] = "2"
        matches, calls = self.refresh(self.end, [self.fixture], {self.fixture["mgdbId"]: [replay]})
        self.assertEqual([match["round"] for match in matches], [38, 16, 1])
        self.assertEqual(calls, 1)
        self.assertTrue(matches[1]["completed"])
        self.assertEqual(matches[-1]["replay"]["id"], "456")

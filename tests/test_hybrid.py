import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import snooker_api
from snooker_bot import run_hybrid
from snooker_state import new_state


NOW = datetime(2026, 12, 4, 12, 40, tzinfo=timezone.utc)
KICKOFF = NOW + timedelta(minutes=20)
SLOTS = snooker_api.quote_slots(snooker_api.DEFAULT_QUOTE_SLOTS)
MATCH = {
    "id": "mt_alice_bob", "date": "2026-12-04", "status": "scheduled", "best_of": 11,
    "player_one": {"name": "Bob", "id": "pl_bob", "score": None},
    "player_two": {"name": "Alice", "id": "pl_alice", "score": None},
}
ODDS = {
    "id": "old-1", "home": "Alice", "away": "Bob", "in_play": False,
    "kickoff_utc": KICKOFF.isoformat(), "polled_at": NOW.isoformat(),
    "quotes": [
        {"group_name": "Match Winner", "side": "Alice", "odds_dec": 1.50, "ts": NOW.isoformat()},
        {"group_name": "Match Winner", "side": "Bob", "odds_dec": 2.40, "ts": NOW.isoformat()},
    ],
}


def snapshot(status, score, changed):
    row = deepcopy(MATCH)
    row["status"] = status
    row["player_one"]["score"], row["player_two"]["score"] = score
    row["record"] = {"last_changed_at": changed.isoformat()}
    if status == "finished":
        row["winner_id"] = "pl_alice"
        row["record"]["result_recorded_at"] = changed.isoformat()
    return row


class HybridTests(unittest.TestCase):
    def setUp(self):
        self.state = new_state()
        self.odds = Mock(return_value={"matches": [ODDS]})
        self.snapshots = Mock(return_value=[MATCH])

    def scan(self, now):
        run_hybrid(self.state, now, self.odds, self.snapshots, lambda: None, SLOTS)

    def test_runs_s1_and_s2_with_only_a_prematch_moviodds_request(self):
        self.scan(NOW)
        first_frame = KICKOFF + timedelta(minutes=20)
        self.snapshots.return_value = [snapshot("in_play", [1, 0], first_frame)]
        self.scan(first_frame)
        signal = self.state["signals"]["old-1"]
        self.assertEqual(signal["snookerapi_match_id"], MATCH["id"])
        self.assertEqual(signal["start_score"], [0, 1])
        next_frame = first_frame + timedelta(minutes=20)
        self.snapshots.return_value = [snapshot("in_play", [1, 1], next_frame)]
        self.scan(next_frame)
        self.assertTrue(signal["s1"])
        end = next_frame + timedelta(minutes=60)
        self.snapshots.return_value = [snapshot("finished", [2, 6], end)]
        self.scan(end)
        self.assertTrue(signal["s2"])
        self.odds.assert_called_once_with("/odds?sport=snooker")

    def test_ambiguous_pairs_and_stale_scores_do_not_trigger(self):
        self.scan(NOW)
        first_frame = KICKOFF + timedelta(minutes=20)
        row = snapshot("in_play", [1, 0], first_frame)
        self.snapshots.return_value = [row, {**row, "id": "mt_other"}]
        self.scan(first_frame)
        self.assertEqual(self.state["signals"], {})
        self.snapshots.return_value = [row]
        self.scan(first_frame + timedelta(minutes=40))
        self.assertEqual(self.state["signals"], {})

    def test_deduplicates_poll_and_respects_the_daily_cap(self):
        self.scan(NOW)
        self.scan(NOW + timedelta(minutes=5))
        self.state["budget"]["odds"] = 2
        self.scan(NOW + timedelta(hours=6))
        self.odds.assert_called_once()
        self.assertEqual(self.snapshots.call_count, 2)

    def test_does_not_spend_moviodds_without_a_scheduled_match(self):
        self.snapshots.return_value = []
        self.scan(NOW)
        self.odds.assert_not_called()

    def test_result_must_agree_with_the_winner_and_known_format(self):
        self.scan(NOW)
        end = KICKOFF + timedelta(hours=2)
        row = snapshot("finished", [6, 2], end)
        self.assertEqual(snooker_api.matched_rows([row], self.state, end), ([], []))
        row = snapshot("finished", [2, 5], end)
        self.assertEqual(snooker_api.matched_rows([row], self.state, end), ([], []))

    @patch("snooker_api.json.load", return_value={"data": [], "meta": {"total": 101, "next_page": 2}})
    @patch("snooker_api.urllib.request.build_opener")
    def test_incomplete_board_is_rejected(self, opener, load):
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            snooker_api.fetch_matches("test-key", NOW)
        opener.return_value.open.assert_called_once()

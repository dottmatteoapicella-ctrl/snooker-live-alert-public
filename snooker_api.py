"""Adapt SnookerAPI.net match snapshots to the existing Snooker rules."""
import json
import re
import urllib.request
from collections import Counter
from datetime import timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from snooker_strategy import fixture_id, player, time_utc

ROME = ZoneInfo("Europe/Rome")
DEFAULT_QUOTE_SLOTS = "13:40,19:40"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch_matches(key, now):
    query = urlencode({
        "from": (now.date() - timedelta(days=1)).isoformat(),
        "to": now.astimezone(ROME).date().isoformat(),
        "per_page": 100,
    })
    request = urllib.request.Request(
        "https://api.snookerapi.net/v1/matches?" + query,
        headers={"Authorization": "Bearer " + key, "Accept": "application/json"},
    )
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=25) as response:
        payload = json.load(response)
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("Malformed SnookerAPI match list")
    meta = payload.get("meta")
    if not isinstance(meta, dict) or type(meta.get("total")) is not int:
        raise ValueError("Missing SnookerAPI pagination metadata")
    if meta["total"] != len(payload["data"]) or meta.get("next_page") or meta.get("next_cursor"):
        raise ValueError("Incomplete SnookerAPI match list")
    return payload["data"]


def quote_slots(value):
    parts = value.split(",")
    if len(parts) != 2 or len(set(parts)) != 2 or any(
        not re.fullmatch(r"(?:0[89]|1[0-9]|2[0-3]):(?:00|20|40)", part) for part in parts
    ):
        raise ValueError("Set two distinct Rome quote slots aligned to the 20-minute monitor")
    return set(parts)


def participants(row):
    sides = [row.get("player_one"), row.get("player_two")]
    if not all(isinstance(side, dict) for side in sides):
        return None
    pair = [player(side) for side in sides]
    if not all(pair) or pair[0] == pair[1]:
        return None
    return sides


def lookup_key(day, pair):
    return day, tuple(sorted(pair))


def has_scheduled_match(rows, now):
    day = now.astimezone(ROME).date().isoformat()
    return any(
        isinstance(row, dict) and row.get("status") == "scheduled" and row.get("date") == day
        and fixture_id(row) and participants(row)
        for row in rows
    )


def status_counts(rows):
    counts = Counter()
    for row in rows:
        if isinstance(row, dict) and row.get("status") in {"scheduled", "in_play", "finished"}:
            counts[row["status"]] += 1
    return dict(counts)


def matched_rows(rows, state, now):
    provider = {}
    for row in rows:
        if not isinstance(row, dict) or not fixture_id(row) or not row.get("date"):
            continue
        sides = participants(row)
        if sides:
            key = lookup_key(row["date"], [player(side) for side in sides])
            provider.setdefault(key, []).append((row, sides))

    cache = {}
    # Open legacy signals can still receive a verified result from the new feed.
    for old in ({**state["prematch"], **state["signals"]}).values():
        kickoff = time_utc(old.get("kickoff"))
        if kickoff and old.get("players"):
            key = lookup_key(kickoff.astimezone(ROME).date().isoformat(), old["players"])
            cache.setdefault(key, []).append(old)

    live_rows = []
    results = []
    for key, entries in provider.items():
        candidates = cache.get(key, [])
        if len(entries) != 1 or len(candidates) != 1:
            continue
        match, sides = entries[0]
        old = candidates[0]
        source_id = fixture_id(match)
        if old.get("snookerapi_match_id", source_id) != source_id or match.get("walkover") is True:
            continue
        if player(sides[0]) != old["players"][0]:
            sides.reverse()
        scores = [side.get("score") for side in sides]
        if not all(type(score) is int and 0 <= score <= 99 for score in scores):
            continue
        base = dict(id=old["id"], home=old["players"][0], away=old["players"][1])
        score_text = f"{scores[0]}-{scores[1]}"
        record = match.get("record") or {}
        if not isinstance(record, dict):
            continue
        if match.get("status") == "in_play":
            changed = time_utc(record.get("last_changed_at"))
            kickoff = time_utc(old["kickoff"])
            if not changed or not kickoff or not kickoff <= changed <= now:
                continue
            # The provider refreshes every five minutes. Alarms still require a live snapshot.
            if now - changed > timedelta(minutes=25):
                continue
            live_rows.append({
                **base, "score": score_text, "kickoff_utc": old["kickoff"], "in_play": True,
                "polled_at": now.isoformat(), "snookerapi_match_id": source_id,
            })
        elif match.get("status") == "finished" and scores[0] != scores[1]:
            winner = 0 if scores[0] > scores[1] else 1
            if not match.get("winner_id") or sides[winner].get("id") != match["winner_id"]:
                continue
            best_of = match.get("best_of")
            if type(best_of) is int and scores[winner] != best_of // 2 + 1:
                continue
            finished = time_utc(record.get("result_recorded_at"))
            if finished:
                results.append({
                    **base, "fixture_id": old["id"], "status": "finished",
                    "final_score": score_text, "finished_at": finished.isoformat(),
                })
    return live_rows, results

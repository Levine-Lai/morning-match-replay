import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


ORIGIN = "https://display-h5-sc.miguvideo.com"
SCHEDULE = "/gateway/vms-match/v6/staticcache/basic/match-list/normal-match-list"
REVIEWS = "/gateway/vms-match/v5/staticcache/basic/all-view-list"
BEIJING = timezone(timedelta(hours=8))
OUTPUT = Path(__file__).resolve().parents[1] / "site" / "matches.js"
WRAPPER = "window.matchSnapshot = "
SEASON = re.compile(r"20\d{2}/20\d{2}")
DURATION = re.compile(r"(?:\d{1,2}:)?\d{1,3}:\d{2}")


def fetch(path):
    request = Request(
        ORIGIN + path,
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.miguvideo.com/"},
    )
    for attempt in range(3):
        try:
            with urlopen(request, timeout=18) as response:
                result = json.load(response)
            if result.get("code") != 200 or not isinstance(result.get("body"), dict):
                raise ValueError("Unexpected Migu response")
            return result["body"]
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def identifier(value):
    value = str(value)
    if not re.fullmatch(r"[0-9]{1,20}", value):
        raise ValueError("Invalid official identifier")
    return value


def safe_label(value):
    return value if isinstance(value, str) and re.fullmatch(r"[\w ·、.&()（）\-]{1,64}", value) else ""


def clean_team(team):
    name = safe_label(team["name"])
    if not name:
        raise ValueError("Unexpected team name")
    image = urlsplit(team.get("image", ""))
    crest = image.geturl() if (
        image.scheme == "https"
        and image.netloc == "img.cmvideo.cn"
        and re.fullmatch(r"/sports/uploadImages/[\w/.-]+\.(?:png|webp|jpg)", image.path)
        and not image.query
        and not image.fragment
    ) else ""
    return {"name": name, "crest": crest}


def clean_video(video):
    duration = str(video.get("duration") or "")
    return {
        "id": identifier(video["pID"]),
        "duration": duration if DURATION.fullmatch(duration) else "",
    }


def clean_match(match, previous, now, recheck_missing):
    match_id = identifier(match["mgdbId"])
    start = datetime.fromtimestamp(match["matchStartTime"] / 1000, BEIJING)
    round_number = int(match["roundId"])
    season = match["seasonName"]
    teams = sorted(match["confrontTeams"], key=lambda team: str(team["isHome"]), reverse=True)
    if not (1 <= round_number <= 38 and SEASON.fullmatch(season)):
        raise ValueError("Unexpected Premier League season or round")
    end = match.get("endTime") or 0
    completed = str(match.get("matchStatus")) == "2" and 0 < end <= now.timestamp() * 1000
    if previous and previous.get("completed", True) and not completed:
        return previous
    replay = previous.get("replay")
    highlights = previous.get("highlights")
    recently_completed = end > (now - timedelta(days=14)).timestamp() * 1000
    needs_video_check = (
        not previous.get("completed", bool(previous))
        or recently_completed
        or recheck_missing and not (replay and highlights)
    )
    if completed and needs_video_check:
        try:
            replay, highlights = get_videos(match_id)
        except (OSError, KeyError, TypeError, ValueError) as error:
            print(f"Review list unavailable for {match_id}: {error}")
    return {
        "id": match_id,
        "season": season,
        "round": round_number,
        "kickoff": start.isoformat(timespec="minutes"),
        "completed": completed,
        "home": clean_team(teams[0]),
        "away": clean_team(teams[1]),
        "replay": replay,
        "highlights": highlights,
    }


def is_full_replay(video):
    if not str(video.get("name") or "").startswith("全场回放"):
        return False
    duration = str(video.get("duration") or "")
    if not DURATION.fullmatch(duration):
        return False
    seconds = sum(int(part) * 60 ** index for index, part in enumerate(reversed(duration.split(":"))))
    return seconds >= 90 * 60


def get_videos(match_id):
    entries = fetch(f"{REVIEWS}/{match_id}/2/miguvideo").get("replayList") or []
    if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
        raise ValueError("Unexpected Migu review list")
    entries = sorted(entries, key=lambda video: int(video.get("sort") or 0))
    replay = next((v for v in entries if is_full_replay(v)), None)
    highlights = next((v for v in entries if v.get("name") == "全场集锦"), None)
    if not highlights:
        highlights = next((v for v in entries if v.get("name") == "超长版集锦"), None)
    return clean_video(replay) if replay else None, clean_video(highlights) if highlights else None


def previous_snapshot():
    if not OUTPUT.exists():
        return {}
    content = OUTPUT.read_text(encoding="utf-8")
    return json.loads(content.removeprefix(WRAPPER).strip().removesuffix(";"))


def schedule(anchor, direction):
    body = fetch(f"{SCHEDULE}/{anchor}/5/{direction}/1/miguvideo")
    matches = body.get("matchList")
    if matches is None and body.get("resultCode") == "SUCCESS" and not body.get("days"):
        return {}
    if not isinstance(matches, dict):
        raise ValueError("Unexpected Premier League schedule")
    return matches


def season_matches(days):
    for games in days.values():
        for game in games:
            if SEASON.fullmatch(str(game.get("seasonName"))) and len(game.get("confrontTeams") or []) == 2:
                yield game


def collect_schedule(current, season, cutoff, full_season):
    by_id = {identifier(game["mgdbId"]): game for game in season_matches(current)}
    directions = ("up", "down") if full_season else ("up",)
    for direction in directions:
        edge = min if direction == "up" else max
        day = edge(current)
        while full_season or day > cutoff:
            try:
                page = schedule(day, direction)
            except (OSError, KeyError, ValueError) as error:
                if full_season:
                    raise
                print(f"Earlier fixtures unavailable: {error}")
                break
            if not page:
                break
            next_day = edge(page)
            if next_day == day or edge(day, next_day) != next_day:
                break
            crossed_season = False
            for game in season_matches(page):
                if game["seasonName"] != season:
                    crossed_season = True
                    continue
                by_id.setdefault(identifier(game["mgdbId"]), game)
            if crossed_season:
                break
            day = next_day
    return by_id


def update(now=None, full_season=False):
    now = now or datetime.now(BEIJING)
    previous = previous_snapshot()
    current = schedule("0", "default")
    current_seasons = {game["seasonName"] for game in season_matches(current)}
    if not current_seasons:
        raise ValueError("Migu returned an empty Premier League schedule")
    season = max(current_seasons)
    last_update = datetime.fromisoformat(previous["updatedAt"]) if previous else now
    cutoff = (min(last_update, now) - timedelta(days=14)).strftime("%Y%m%d")
    cached = {match["id"]: match for match in previous.get("matches", [])}
    full_season = full_season or season not in {match["season"] for match in cached.values()}
    by_id = collect_schedule(current, season, cutoff, full_season)
    with ThreadPoolExecutor(max_workers=5) as pool:
        refreshed = pool.map(
            lambda item: clean_match(item[1], cached.get(item[0], {}), now, full_season),
            by_id.items(),
        )
        cached.update((match["id"], match) for match in refreshed)

    matches = sorted(cached.values(), key=lambda match: (match["kickoff"], match["id"]), reverse=True)
    completed = sum(match.get("completed", True) for match in matches)
    if previous.get("matches") == matches:
        print(f"Unchanged. {len(matches)} fixtures, {completed} completed.")
        return
    data = {"updatedAt": now.isoformat(timespec="seconds"), "matches": matches}
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    OUTPUT.write_text(f"{WRAPPER}{payload};\n", encoding="utf-8", newline="\n")
    print(f"Updated {len(matches)} fixtures, {completed} completed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--full-season", action="store_true", help="Load every schedule page for the active season")
    update(full_season=parser.parse_args().full_season)

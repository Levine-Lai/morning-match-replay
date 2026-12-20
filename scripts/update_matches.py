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
        "duration": duration if re.fullmatch(r"(?:\d{1,2}:)?\d{1,2}:\d{2}", duration) else "",
    }


def add_videos(match, previous):
    match_id = identifier(match["mgdbId"])
    start = datetime.fromtimestamp(match["matchStartTime"] / 1000, BEIJING)
    round_number = int(match["roundId"])
    season = match["seasonName"]
    teams = sorted(match["confrontTeams"], key=lambda team: str(team["isHome"]), reverse=True)
    if not (1 <= round_number <= 38 and isinstance(season, str) and re.fullmatch(r"20\d{2}/20\d{2}", season)):
        raise ValueError("Unexpected Premier League season or round")
    try:
        replay, highlights = get_videos(match_id)
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(f"Review list unavailable for {match_id}: {error}")
        replay = previous.get("replay")
        highlights = previous.get("highlights")
    return {
        "id": match_id,
        "season": season,
        "round": round_number,
        "kickoff": start.isoformat(timespec="minutes"),
        "home": clean_team(teams[0]),
        "away": clean_team(teams[1]),
        "replay": replay,
        "highlights": highlights,
    }


def get_videos(match_id):
    entries = fetch(f"{REVIEWS}/{match_id}/2/miguvideo").get("replayList") or []
    if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
        raise ValueError("Unexpected Migu review list")
    entries = sorted(entries, key=lambda video: int(video.get("sort") or 0))
    replay = next((v for v in entries if str(v.get("name") or "").startswith("全场回放")
                   and str(v.get("duration") or "").count(":") == 2), None)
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
    matches = fetch(f"{SCHEDULE}/{anchor}/5/{direction}/1/miguvideo")["matchList"]
    if not isinstance(matches, dict):
        raise ValueError("Unexpected Premier League schedule")
    return matches


def update(now=None):
    now = now or datetime.now(BEIJING)
    oldest = now - timedelta(days=14)
    previous = previous_snapshot()
    by_id = {}
    current = schedule("0", "default")
    if not current:
        raise ValueError("Migu returned an empty Premier League schedule")
    try:
        recent = schedule(min(current), "up")
    except (OSError, KeyError, ValueError) as error:
        print(f"Earlier fixtures unavailable: {error}")
        recent = {}
    for days in (recent, current):
        for games in days.values():
            for game in games:
                if str(game.get("matchStatus")) != "2" or len(game.get("confrontTeams") or []) != 2:
                    continue
                end = game.get("endTime") or 0
                if oldest.timestamp() * 1000 < end <= now.timestamp() * 1000:
                    by_id[identifier(game["mgdbId"])] = game
    cached = {match["id"]: match for match in previous.get("matches", [])}
    with ThreadPoolExecutor(max_workers=5) as pool:
        matches = list(pool.map(add_videos, by_id.values(), (cached.get(match_id, {}) for match_id in by_id)))

    # Keep recent previously confirmed fixtures if the rolling official schedule omits them.
    new_ids = {match["id"] for match in matches}
    matches.extend(match for match in previous.get("matches", [])
                   if match["id"] not in new_ids and datetime.fromisoformat(match["kickoff"]) >= oldest)
    matches.sort(key=lambda match: (match["kickoff"], match["id"]), reverse=True)
    if previous.get("matches") == matches:
        print(f"Unchanged. {len(matches)} completed fixtures.")
        return
    data = {"updatedAt": now.isoformat(timespec="seconds"), "matches": matches}
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    OUTPUT.write_text(f"{WRAPPER}{payload};\n", encoding="utf-8", newline="\n")
    print(f"Updated {len(matches)} completed fixtures.")


if __name__ == "__main__":
    update()

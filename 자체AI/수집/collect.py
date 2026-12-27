"""Collect the builds of the league's top characters from the game's official site.

    python 자체AI/수집/collect.py ladder  [--league Covens] [--top 2000]
    python 자체AI/수집/collect.py builds  [--league Covens] [--limit 500] [--to-rank 10000]
    python 자체AI/수집/collect.py status  [--league Covens]

Step 1 (ladder) saves who is on the ladder. Step 2 (builds) downloads, for each character
whose profile is public, the equipped items with their gems and the passive tree: the same
data Path of Building's own "Import from website" reads. Both steps can be stopped and
started again; what is already on disk is skipped.

Rules this keeps to:
- only the official site (pathofexile.com). poe.ninja does not allow other programs to
  read its builds data, so it is not used.
- the request pace the site announces in its X-Rate-Limit headers, plus a margin, and a
  full stop when the site says "too many requests".
- private characters are never requested. Account names stay in 자체AI/data/, which is not
  uploaded to GitHub.
"""
from __future__ import annotations

import argparse
import http.client
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
SITE = "https://www.pathofexile.com"
AGENT = "pob-ai data collection (github.com/gks930620/pob-ai)"
PAGE = 200  # the ladder gives at most this many entries per request


class Pace:
    """Waits between requests so that no announced limit is reached.

    The site sends e.g. "X-Rate-Limit-Ip: 5:5:10,10:10:30" = at most 5 requests per 5 s
    (else locked out 10 s) and 10 per 10 s. We use at most 80% of every limit."""

    def __init__(self, floor: float) -> None:
        self.gap, self.floor, self.last = floor, floor, 0.0

    def wait(self) -> None:
        pause = self.last + self.gap - time.time()
        if pause > 0:
            time.sleep(pause)
        self.last = time.time()

    def learn(self, headers) -> None:
        gap = self.floor
        for kind in (headers.get("X-Rate-Limit-Rules") or "").split(","):
            for rule in (headers.get(f"X-Rate-Limit-{kind.strip()}") or "").split(","):
                parts = rule.split(":")
                if len(parts) == 3 and int(parts[0]) > 0:
                    gap = max(gap, 1.25 * int(parts[1]) / int(parts[0]))
        self.gap = gap


PACES: dict[str, Pace] = {}  # one per limit the site names (X-Rate-Limit-Policy)
POLICY: dict[str, str] = {}  # which limit each kind of address falls under, learned from answers


# the site closed (maintenance) or no internet: wait longer and longer, then every half hour for as long as it takes
OUTAGE = [30, 120, 300, 900, 1800]


def outage(n: int) -> int:
    return OUTAGE[min(n, len(OUTAGE) - 1)]


def get(url: str, pace: Pace):
    """JSON of the address, or None when the character is private or gone.

    Items and passive trees turned out to have separate limits, so each kind of request is
    paced by the limit the site itself names for it. If two kinds share a limit they share
    the pace, because they then share the name."""
    kind = url.split("?")[0]
    slowed = down = 0
    while slowed < 4:
        pace = PACES.get(POLICY.get(kind, ""), pace)
        pace.wait()
        req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                pace = settle(kind, pace, r.headers)
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as ex:
            pace = settle(kind, pace, ex.headers)
            if ex.code == 429:  # asked to slow down: do exactly what it says, then go slower
                rest = int(ex.headers.get("Retry-After") or 120)
                print(f"  the site asked for a pause of {rest}s", flush=True)
                time.sleep(rest + 5)
                pace.floor *= 1.5
                slowed += 1
                continue
            if ex.code in (403, 404):
                return None
            if ex.code < 500:
                raise
            reason = f"error {ex.code}"
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError, ValueError) as ex:
            reason = str(ex)[:80]
        print(f"  the site does not answer ({reason}); next try in {outage(down)}s", flush=True)
        time.sleep(outage(down))
        down += 1
    # not "this character is private": stop, so nothing is written down as unavailable by mistake
    sys.exit("The site keeps asking for pauses. Stopped; run again later and it continues where it was.")


def settle(kind: str, pace: Pace, headers) -> Pace:
    """Remember which limit this kind of address has and keep one pace per limit."""
    name = headers.get("X-Rate-Limit-Policy") or ""
    if name:
        if name not in PACES:
            PACES[name] = Pace(pace.floor)
            PACES[name].last = pace.last
        POLICY[kind] = name
        pace = PACES[name]
    pace.learn(headers)
    return pace


def ladder(league: str, top: int) -> None:
    out = DATA / league / "ladder.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    have = sum(1 for _ in out.open(encoding="utf-8")) if out.exists() else 0
    pace = Pace(3.0)
    with out.open("a", encoding="utf-8") as f:
        while have < top:
            q = urllib.parse.urlencode({"limit": min(PAGE, top - have), "offset": have})
            page = get(f"{SITE}/api/ladders/{urllib.parse.quote(league)}?{q}", pace)
            entries = (page or {}).get("entries") or []
            if not entries:
                break
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
            have += len(entries)
            print(f"  ladder: {have} / {top}", flush=True)
    print(f"{out}: {have} characters")


def entries(league: str) -> list[dict]:
    path = DATA / league / "ladder.jsonl"
    if not path.exists():
        sys.exit("Run the 'ladder' step first.")
    out = []
    for line in path.open(encoding="utf-8"):
        try:
            out.append(json.loads(line))
        except ValueError:
            pass   # an empty line, or one cut short when the window was closed
    return out


def builds(league: str, limit: int, to_rank: int = 0) -> None:
    raw = DATA / league / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    skipped = DATA / league / "unavailable.txt"
    gone = set(skipped.read_text(encoding="utf-8").split()) if skipped.exists() else set()
    pace = Pace(2.0)
    done = 0
    for e in entries(league):
        if done >= limit:
            break
        rank = e["rank"]
        if to_rank and rank > to_rank:
            continue
        target = raw / f"{rank:05d}.json"
        if target.exists() or str(rank) in gone or not e.get("public"):
            continue
        q = urllib.parse.urlencode({"accountName": e["account"]["name"], "character": e["character"]["name"], "realm": "pc"})
        items = get(f"{SITE}/character-window/get-items?{q}", pace)
        tree = get(f"{SITE}/character-window/get-passive-skills?{q}", pace) if items else None
        if not items or not tree:
            with skipped.open("a", encoding="utf-8") as f:
                f.write(f"{rank}\n")
            continue
        part = target.with_suffix(".part")   # whole or not at all: a half file would be skipped as "done" for ever
        part.write_text(json.dumps({"ladder": e, "items": items, "passives": tree}, ensure_ascii=False), encoding="utf-8")
        part.replace(target)
        done += 1
        if done % 10 == 0 or done == limit:
            pacing = ", ".join(f"{n.replace('backend-', '').replace('-request-limit', '')} every {x.gap:.0f}s" for n, x in PACES.items())
            print(f"  builds: {done} this run, rank {rank} ({pacing})", flush=True)
    print(f"{raw}: {len(list(raw.glob('*.json')))} builds on disk")


def status(league: str) -> None:
    folder = DATA / league
    all_ = entries(league)
    public = sum(1 for e in all_ if e.get("public"))
    have = len(list((folder / "raw").glob("*.json"))) if (folder / "raw").exists() else 0
    print(f"ladder: {len(all_)} characters, {public} public; builds on disk: {have}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("step", choices=["ladder", "builds", "status"])
    p.add_argument("--league", default="Covens")
    p.add_argument("--top", type=int, default=2000, help="ladder: how many ranks to list")
    p.add_argument("--limit", type=int, default=500, help="builds: how many to download in this run")
    p.add_argument("--to-rank", type=int, default=0, help="builds: leave out characters below this ladder rank")
    a = p.parse_args()
    {"ladder": lambda: ladder(a.league, a.top), "builds": lambda: builds(a.league, a.limit, a.to_rank), "status": lambda: status(a.league)}[a.step]()

"""Prices from the official trade site, so builds can be judged by what they cost.

    python 자체AI/가격/prices.py uniques  [--league Covens] [--realm kakao]   price every unique the builds use
    python 자체AI/가격/prices.py builds   [--league Covens] [--realm kakao]   cost of each build + report

Step 1 asks the trade site, for each unique item the collected builds wear, how many are listed
and what the cheapest ten ask. Listings of sellers who are offline count too: on the Korean
server only a few sellers are online at any moment (Dying Sun: 2 online, over 1,000 listed). Step 2 adds up those prices per build and sorts builds into
budget groups. Rare items are not priced yet: their price depends on the exact modifiers.

Writes data/<league>/가격/uniques_<realm>.json and data/<league>/가격/가격_<realm>.md.

Same rules as the collector: the pace the site announces in its X-Rate-Limit headers with a
margin, and a full stop when it says "too many requests". Prices older than a day are asked again.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
sys.path.insert(0, str(HERE.parent / "수집"))
sys.path.insert(0, str(HERE.parent.parent / "bridge"))
import trade  # noqa: E402
from collect import PACES, POLICY, Pace, settle  # noqa: E402

AGENT = "pob-ai price research (github.com/gks930620/pob-ai)"
FRESH = 24 * 3600
TO_CHAOS = {"chaos": 1.0}


def paced_request(url: str, body: dict | None = None) -> object:
    """Replaces trade.py's request: one pace per limit the trade site names, as in the collector."""
    kind = url.split("/api/trade/")[1].split("/")[0] if "/api/trade/" in url else url
    pace = PACES.get(POLICY.get(kind, ""), None) or PACES.setdefault("start:" + kind, Pace(6.0))
    for _ in range(4):
        pace = PACES.get(POLICY.get(kind, ""), pace)
        pace.wait()
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"User-Agent": AGENT, "Accept": "application/json"}
        if data:
            headers["Content-Type"] = "application/json"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=40) as r:
                settle(kind, pace, r.headers)
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as ex:
            pace = settle(kind, pace, ex.headers)
            if ex.code == 429:
                rest = int(ex.headers.get("Retry-After") or 120)
                print(f"  the trade site asked for a pause of {rest}s", flush=True)
                time.sleep(rest + 5)
                pace.floor *= 1.5
                continue
            raise trade.TradeError(f"trade site answered {ex.code}") from None
    raise trade.TradeError("trade site kept refusing")


trade._request = paced_request


def builds(league: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / league / "summary.jsonl").open(encoding="utf-8") if line.strip()]


def unique_names(rows: list[dict]) -> list[str]:
    seen: dict[str, int] = {}
    for r in rows:
        for i in r["items"]:
            if i.get("rarity") == "UNIQUE" and i.get("name"):
                n = i["name"].split(",")[0].strip()
                seen[n] = seen.get(n, 0) + 1
    return sorted(seen, key=lambda n: -seen[n])


def rates(realm: str, league: str) -> None:
    for cur in ("divine", "exalted"):
        r = trade.currency_rate(cur, "chaos", realm=realm, league=league)
        if r.get("rate"):
            TO_CHAOS[cur] = r["rate"]
    print(f"  rates: 1 divine = {TO_CHAOS.get('divine', '?')} chaos, 1 exalted = {TO_CHAOS.get('exalted', '?')} chaos")


def price_uniques(league: str, realm: str) -> None:
    out = DATA / league / "가격"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"uniques_{realm}.json"
    table = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    market = trade.current_league(realm) if league == "Covens" else league
    rates(realm, market)
    table["_rates"] = {"time": time.time(), **TO_CHAOS}
    names = unique_names(builds(league))
    todo = [n for n in names if time.time() - (table.get(n) or {}).get("time", 0) > FRESH
            or (table.get(n) or {}).get("status") != "any"]
    print(f"{len(names)} uniques, {len(todo)} to ask", flush=True)
    for k, name in enumerate(todo, 1):
        try:
            r = trade.price(name=name, realm=realm, league=market, limit=10, online=False)
        except trade.TradeError as ex:
            table[name] = {"time": time.time(), "error": str(ex)[:120]}
            continue
        chaos = sorted(p["price"] * TO_CHAOS[p["currency"]] for p in r["cheapest"]
                       if p.get("price") and p.get("currency") in TO_CHAOS)
        table[name] = {"time": time.time(), "status": "any", "listed": r["totalListings"],
                       "chaos": [round(c, 1) for c in chaos]}
        if k % 10 == 0 or k == len(todo):
            path.write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
            print(f"  {k} / {len(todo)}", flush=True)
    path.write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")


def typical(entry: dict) -> tuple[float | None, bool]:
    """A fair asking price and whether the price depends on the item's modifiers.

    The very cheapest listings are often bait, so this takes the 3rd cheapest when there are
    enough. When the cheapest ten already differ more than 5x, the item's value depends on its
    modifiers and this is only the floor."""
    c = (entry or {}).get("chaos") or []
    if not c:
        return None, False
    pick = c[min(2, len(c) - 1)]
    return pick, len(c) >= 5 and c[-1] > 5 * max(c[0], 1)


def budget(chaos: float, divine: float) -> str:
    d = chaos / divine
    if d < 5:
        return "저자본 (5 디바인 미만)"
    if d < 30:
        return "중자본 (5~30 디바인)"
    if d < 150:
        return "고자본 (30~150 디바인)"
    return "초고자본 (150 디바인 이상)"


def price_builds(league: str, realm: str) -> None:
    out = DATA / league / "가격"
    table = json.loads((out / f"uniques_{realm}.json").read_text(encoding="utf-8"))
    divine = table["_rates"].get("divine") or 150
    rows = []
    for r in builds(league):
        worn = [i for i in r["items"] if i.get("slot") and "Swap" not in i["slot"]]
        if len(worn) < 8 or r["info"].get("mainSkill") in (None, "Default Attack"):
            continue
        total, varies, missing, rare = 0.0, [], [], 0
        for i in worn:
            if i.get("rarity") == "UNIQUE":
                n = i["name"].split(",")[0].strip()
                p, v = typical(table.get(n))
                if p is None:
                    missing.append(n)
                    continue
                total += p
                if v:
                    varies.append(n)
            elif i.get("rarity") == "RARE":
                rare += 1
        rows.append({"rank": r["rank"], "skill": r["info"].get("mainSkill"), "asc": r["tree"].get("ascendancy") or r["class"],
                     "chaos": round(total), "group": budget(total, divine), "varies": varies, "missing": missing, "rare": rare})
    (out / f"builds_{realm}.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    lines = [f"# 빌드 가격 ({'한국 서버' if realm == 'kakao' else '글로벌 서버'} 거래소 기준)", "",
             f"1 디바인 = {divine:g} 카오스. 고유 아이템만 더한 값입니다. 희귀 아이템 값은 아직 포함하지 않았습니다.", ""]
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r)
    lines += ["## 자본별 빌드 수", "", "| 구분 | 빌드 수 |", "|---|---|"]
    for g in ("저자본 (5 디바인 미만)", "중자본 (5~30 디바인)", "고자본 (30~150 디바인)", "초고자본 (150 디바인 이상)"):
        lines.append(f"| {g} | {len(groups.get(g, []))} |")
    lines += ["", "## 빌드별", "", "| 순위 | 주 스킬 | 전직 | 고유 아이템 합계 (디바인) | 옵션 따라 값이 다른 것 |", "|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: r["chaos"]):
        lines.append(f"| {r['rank']} | {r['skill']} | {r['asc']} | {r['chaos'] / divine:,.1f} | {', '.join(r['varies']) or '-'} |")
    names = [(n, e) for n, e in table.items() if not n.startswith("_")]
    scarce = sorted((e.get("listed", 0), n) for n, e in names if "listed" in e and e["listed"] < 5)
    lines += ["", "## 구하기 어려운 고유 아이템 (등록된 매물 5개 미만, 접속 안 한 판매자 포함)", ""]
    lines += [f"- {n}: {k}개" for k, n in scarce] or ["- 없음"]
    lines += ["", "주의: 거래소 가격은 판매자가 부른 값이지 실제 거래된 값이 아닙니다. "
              "'옵션 따라 값이 다른 것'은 가장 싼 쪽 값이라 실제 빌드에 들어간 것은 훨씬 비쌀 수 있습니다."]
    (out / f"가격_{realm}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{out / f'가격_{realm}.md'}: {len(rows)} builds")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("step", choices=["uniques", "builds"])
    p.add_argument("--league", default="Covens")
    p.add_argument("--realm", default="kakao", choices=["kakao", "global"])
    a = p.parse_args()
    (price_uniques if a.step == "uniques" else price_builds)(a.league, a.realm)

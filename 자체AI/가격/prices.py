"""Prices from the official trade site, so builds can be judged by what they cost.

    python 자체AI/가격/prices.py uniques  [--league Covens] [--realm kakao]   price every unique the builds use
    python 자체AI/가격/prices.py rares    [--limit 50]                        price rare armour and jewellery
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
import re
import urllib.parse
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
from collect import OUTAGE, PACES, POLICY, Pace, settle  # noqa: E402

AGENT = "pob-ai price research (github.com/gks930620/pob-ai)"
FRESH = 7 * 24 * 3600   # a week: prices move slower than the asking takes
TO_CHAOS = {"chaos": 1.0}


def paced_request(url: str, body: dict | None = None) -> object:
    """Replaces trade.py's request: one pace per limit the trade site names, as in the collector."""
    kind = url.split("/api/trade/")[1].split("/")[0] if "/api/trade/" in url else url
    pace = PACES.get(POLICY.get(kind, ""), None) or PACES.setdefault("start:" + kind, Pace(6.0))
    refused, down = 0, 0
    while True:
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
                refused += 1
                if refused >= 4:
                    raise trade.TradeError("trade site kept refusing") from None
                rest = int(ex.headers.get("Retry-After") or 120)
                print(f"  the trade site asked for a pause of {rest}s", flush=True)
                time.sleep(rest + 5)
                pace.floor *= 1.5
                continue
            if ex.code < 500:
                raise trade.TradeError(f"trade site answered {ex.code}") from None
            why = f"error {ex.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as ex:
            why = type(ex).__name__  # no connection, or a maintenance page instead of an answer
        # the site is down (maintenance, patch): wait it out as the collector does
        if down >= len(OUTAGE):
            raise trade.TradeError(f"trade site stayed down ({why})")
        print(f"  the trade site does not answer ({why}); next try in {OUTAGE[down]}s", flush=True)
        time.sleep(OUTAGE[down])
        down += 1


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
    # cheap items are often listed for other orbs; without their worth the listing is lost
    for cur in ("divine", "exalted", "alch", "vaal", "fusing", "chance", "regal", "gcp", "chrome",
                "jewellers", "alt", "scour", "annul", "mirror"):
        r = trade.currency_rate(cur, "chaos", realm=realm, league=league)
        if r.get("rate"):
            # few people trade the small orbs here and the offers are wild (a Chance Orb "for 50 chaos");
            # none of them is worth more than a chaos, so a listing in them counts as that at most
            TO_CHAOS[cur] = r["rate"] if cur in ("divine", "exalted", "mirror") else min(r["rate"], 1.0)
    print("  rates in chaos: " + ", ".join(f"{k} {v:g}" for k, v in TO_CHAOS.items()), flush=True)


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


UNKNOWN = "모름 (값을 모르는 아이템이 있음)"


def at_least(chaos: float, divine: float, unknown: int) -> str:
    """A price cell: what is known, and how many items are not in it. Never 0 for "not known"."""
    if not unknown:
        return f"{chaos / divine:,.1f}"
    return "모름" if chaos <= 0 else f"{chaos / divine:,.1f} + 모름 {unknown}개"


def price_builds(league: str, realm: str) -> None:
    out = DATA / league / "가격"
    table = json.loads((out / f"uniques_{realm}.json").read_text(encoding="utf-8"))
    divine = table["_rates"].get("divine") or 150
    rare_path = out / f"rares_{realm}.json"
    rare_table = json.loads(rare_path.read_text(encoding="utf-8")) if rare_path.exists() else {}
    rare_builds = {int(k): v for k, v in rare_table.get("_builds", {}).items()}
    rows = []
    for r in builds(league):
        worn = [i for i in r["items"] if i.get("slot") and "Swap" not in i["slot"]]
        # spectre builds have a main skill but no damage PoB can see; they still have a price
        if not r["info"].get("mainSkill") or r["info"].get("worn", 0) < 8:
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
        rare_total, rare_priced = 0.0, None
        if r["rank"] in rare_builds:
            rare_priced = 0
            for x in rare_builds[r["rank"]]:
                p, _ = typical(rare_table.get(x["sig"]))
                if p is not None:
                    rare_total += p
                    rare_priced += 1
        total_all = total + rare_total
        rare_unknown = rare if rare_priced is None else len(rare_builds[r["rank"]]) - rare_priced
        # with something unpriced the sum is only a floor: it can prove a build dear, never cheap
        unknown = len(missing) + rare_unknown
        group = budget(total_all, divine)
        if unknown and total_all / divine < 150:
            group = UNKNOWN
        rows.append({"unknown": unknown, "rare_unknown": rare_unknown, "rank": r["rank"], "skill": r["info"].get("mainSkill"), "asc": r["tree"].get("ascendancy") or r["class"],
                     "chaos": round(total_all), "unique_chaos": round(total), "rare_chaos": round(rare_total),
                     "rare_priced": rare_priced, "group": group, "varies": varies, "missing": missing, "rare": rare})
    (out / f"builds_{realm}.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    lines = [f"# 빌드 가격 ({'한국 서버' if realm == 'kakao' else '글로벌 서버'} 거래소 기준)", "",
             f"1 디바인 = {divine:g} 카오스. 고유 아이템 값에, 어림한 희귀 방어구·장신구 값을 더했습니다. "
             "희귀 무기와 주얼, 젬 값은 아직 들어 있지 않아서 합계는 모두 '최소'입니다. "
             "값을 모르는 아이템은 0으로 치지 않고 '모름'으로 적었습니다.", ""]
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r)
    lines += ["## 자본별 빌드 수", "", "| 구분 | 빌드 수 |", "|---|---|"]
    for g in ("저자본 (5 디바인 미만)", "중자본 (5~30 디바인)", "고자본 (30~150 디바인)", "초고자본 (150 디바인 이상)", UNKNOWN):
        lines.append(f"| {g} | {len(groups.get(g, []))} |")
    lines += ["", "## 빌드별 (디바인)", "", "| 순위 | 주 스킬 | 전직 | 합계 | 고유 | 희귀 | 옵션 따라 값이 다른 것 |", "|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: r["chaos"]):
        known = "모름" if r["unknown"] else "최소 0.1 디바인 미만"
        if r["chaos"] / divine >= 0.05:
            known = f"최소 {r['chaos'] / divine:,.1f} 디바인"
        unique = at_least(r["unique_chaos"], divine, len(r["missing"]))
        rare = at_least(r["rare_chaos"], divine, r["rare_unknown"])
        total = "모름" if r["unknown"] and r["chaos"] <= 0 else known
        lines.append(f"| {r['rank']} | {r['skill']} | {r['asc']} | {total} | {unique} | {rare} | "
                     f"{', '.join(r['varies']) or '-'} |")
    names = [(n, e) for n, e in table.items() if not n.startswith("_")]
    scarce = sorted((e.get("listed", 0), n) for n, e in names if "listed" in e and e["listed"] < 5)
    lines += ["", "## 구하기 어려운 고유 아이템 (등록된 매물 5개 미만, 접속 안 한 판매자 포함)", ""]
    lines += [f"- {n}: {k}개" for k, n in scarce] or ["- 없음"]
    lines += ["", "주의: 거래소 가격은 판매자가 부른 값이지 실제 거래된 값이 아닙니다. "
              "'옵션 따라 값이 다른 것'은 가장 싼 쪽 값이라 실제 빌드에 들어간 것은 훨씬 비쌀 수 있습니다."]
    (out / f"가격_{realm}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{out / f'가격_{realm}.md'}: {len(rows)} builds")


# ---------------------------------------------------------------------------
# Rare items: priced by what a similar item costs
# ---------------------------------------------------------------------------
CATEGORY = {"Helm": "armour.helmet", "BodyArmour": "armour.chest", "Gloves": "armour.gloves",
            "Boots": "armour.boots", "Belt": "accessory.belt", "Ring": "accessory.ring",
            "Ring2": "accessory.ring", "Amulet": "accessory.amulet",
            # weapons and off hands are asked for by their base, which says more than a category
            "Weapon": None, "Offhand": None}
VERSION = "v2"   # rare questions of an older kind are not reused
# Modifiers that make a rare item dear. A buyer looks for these first; life and resistances come after.
VALUABLE = re.compile(r"to Level of|Critical Strike|Suppress Spell|Damage over Time Multiplier|"
                      r"increased (Attack|Cast) Speed|to maximum (Fire|Cold|Lightning|Chaos|all Elemental) Resistance|"
                      r"increased maximum (Life|Energy Shield)|increased Spell Damage|increased Physical Damage|"
                      r"^Adds # to #|Socketed Skills deal|Reservation Efficiency|"
                      r"^Minions (have|deal)|Penetrate|with Attack Skills|additional (Arrow|Projectile)|"
                      r"increased Elemental Damage$|Physical Damage Reduction|"
                      r"maximum number of|Gain #% of")
MARKUP = re.compile(r"\[(?:[^|\]]*\|)?([^\]]*)\]")
# what the trade site adds up itself ("pseudo" stats), and the least that counts as worth asking for
PSEUDO = {"life": ("pseudo.pseudo_total_life", 40), "res": ("pseudo.pseudo_total_elemental_resistance", 30),
          "chaos": ("pseudo.pseudo_total_chaos_resistance", 15), "es": ("pseudo.pseudo_total_energy_shield", 30),
          "speed": ("pseudo.pseudo_increased_movement_speed", 20)}
LINES = [(re.compile(r"^\+(\d+) to maximum Life$"), "life", 1),
         (re.compile(r"^\+(\d+) to maximum Energy Shield$"), "es", 1),
         (re.compile(r"^\+(\d+)% to (Fire|Cold|Lightning) Resistance$"), "res", 1),
         (re.compile(r"^\+(\d+)% to (Fire|Cold|Lightning) and (Fire|Cold|Lightning) Resistances$"), "res", 2),
         (re.compile(r"^\+(\d+)% to all Elemental Resistances$"), "res", 3),
         (re.compile(r"^\+(\d+)% to Chaos Resistance$"), "chaos", 1),
         (re.compile(r"^\+(\d+)% to (Fire|Cold|Lightning) and Chaos Resistances$"), "both", 1),
         (re.compile(r"^(\d+)% increased Movement Speed$"), "speed", 1)]


def rare_profile(item: dict) -> dict:
    """The few numbers a buyer of this kind of item searches by."""
    got: dict[str, int] = {}
    for key in ("implicitMods", "explicitMods", "craftedMods", "fracturedMods"):
        for m in item.get(key) or []:
            text = m.get("description") if isinstance(m, dict) else m
            for pat, kind, times in LINES:
                hit = pat.match(text or "")
                if hit:
                    v = int(hit.group(1)) * times
                    for k in (("res", "chaos") if kind == "both" else (kind,)):
                        got[k] = got.get(k, 0) + v
    # ask for 85% of each value, rounded down to tens, so similar items share one question
    return {k: (v * 85 // 100) // 10 * 10 for k, v in got.items() if v >= PSEUDO[k][1]}


def mod_text(m) -> str:
    """'+1 to [Strength|Strength]' -> '+1 to Strength'."""
    return MARKUP.sub(r"\1", m.get("description") if isinstance(m, dict) else m)


def valuable_mods(item: dict, weapon: bool) -> list[tuple[str, int]]:
    """(trade filter id, least value to ask for) of the dear modifiers, strongest kinds first."""
    out = []
    for m in (item.get("explicitMods") or []) + (item.get("fracturedMods") or []):
        if isinstance(m, dict) and (m.get("flags") or {}).get("crafted"):
            continue          # crafted modifiers are cheap to add, a buyer does not pay for them
        text = mod_text(m)
        nums = [float(x) for x in trade.NUM.findall(text)]
        shape = trade.NUM.sub("#", text)
        if "\n" in text or not nums or not VALUABLE.search(shape):
            continue
        want = shape.replace("+#", "#").lower()
        hits = [h for h in trade.find_stats(shape, 60) if h["kind"] == "explicit"
                and h["text"].replace("+#", "#").replace(" (Local)", "").lower() == want]
        # a weapon's own damage and speed lines are filed as "(Local)"
        hits.sort(key=lambda h: ("(Local)" in h["text"]) != weapon)
        if not hits:
            continue
        v = sum(abs(x) for x in nums[:2]) / min(len(nums), 2)
        least = int(v) if v < 5 else int(v * 0.8)
        if hits[0]["id"] not in dict(out):
            out.append((hits[0]["id"], least))
    return out[:5]


def rare_items(league: str, limit: int):
    folder = DATA / league
    # only builds the price list shows: a main skill and gear on
    wanted = {int(r["rank"]) for r in builds(league) if r["info"].get("mainSkill") and r["info"].get("worn", 0) >= 8}
    done = 0
    for raw in sorted((folder / "raw").glob("*.json")):
        if done >= limit:
            break
        if int(raw.stem) not in wanted:
            continue
        d = json.loads(raw.read_text(encoding="utf-8"))
        items = [i for i in (d.get("items") or {}).get("items", []) if i.get("frameType") == 2 and i.get("inventoryId") in CATEGORY]
        if not items:
            continue
        done += 1
        yield raw.stem, items


def price_rares(league: str, realm: str, limit: int) -> None:
    out = DATA / league / "가격"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"rares_{realm}.json"
    table = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    builds_out: dict[str, list] = table.setdefault("_builds", {})
    site = trade.REALMS[realm]
    market = trade.current_league(realm) if league == "Covens" else league
    rates(realm, market)
    table["_rates"] = {"time": time.time(), **TO_CHAOS}
    asked = 0
    for rank, items in rare_items(league, limit):
        rows = []
        for it in items:
            prof = rare_profile(it)
            slot = it["inventoryId"]
            weapon = CATEGORY[slot] is None
            dear = valuable_mods(it, weapon)
            what = it.get("baseType") if weapon else CATEGORY[slot]
            if not what:
                continue
            sig = "|".join([VERSION, what, ",".join(f"{k}{v}" for k, v in sorted(prof.items())),
                            ",".join(f"{k}>{v}" for k, v in sorted(dear))])
            rows.append({"slot": slot, "sig": sig})
            if (not prof and not dear) or (sig in table and time.time() - table[sig]["time"] < FRESH):
                continue
            # the three strongest numbers are enough to say what kind of item it is
            strongest = sorted(prof.items(), key=lambda kv: -kv[1] / PSEUDO[kv[0]][1])[:3 if not dear else 2]
            kind = {"type": trade._local_names(realm).get("type:" + what.lower(), {}).get("type", what)} if weapon \
                else {"filters": {"category": {"option": what}}}
            groups = [{"type": "and", "filters": [{"id": PSEUDO[k][0], "value": {"min": v}} for k, v in strongest]}]
            if dear:   # most of the dear modifiers, not all: an exact twin is rarely for sale
                groups.append({"type": "count", "value": {"min": max(1, len(dear) - 1)},
                               "filters": [{"id": i, "value": {"min": v}} for i, v in dear]})
            query = {"status": {"option": "any"}, "stats": groups,
                     "filters": {"type_filters": {"filters": {"rarity": {"option": "rare"}}}}}
            if weapon:
                query["type"] = kind["type"]
            else:
                query["filters"]["type_filters"]["filters"]["category"] = kind["filters"]["category"]
            try:
                found = paced_request(f"{site}/api/trade/search/{urllib.parse.quote(market)}",
                                      {"query": query, "sort": {"price": "asc"}})
                ids = found.get("result", [])[:10]
                chaos = []
                if ids:
                    got = paced_request(f"{site}/api/trade/fetch/{','.join(ids)}?query={found['id']}")
                    for row in got.get("result", []):
                        pr = ((row or {}).get("listing") or {}).get("price") or {}
                        if pr.get("amount") and pr.get("currency") in TO_CHAOS:
                            chaos.append(round(pr["amount"] * TO_CHAOS[pr["currency"]], 1))
                table[sig] = {"time": time.time(), "listed": found.get("total", 0), "chaos": sorted(chaos)}
            except trade.TradeError as ex:
                table[sig] = {"time": time.time(), "error": str(ex)[:120]}
            asked += 1
            if asked % 10 == 0:
                path.write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
                print(f"  {asked} questions, build {rank}", flush=True)
        builds_out[rank] = rows
    path.write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    print(f"{path}: {asked} questions asked, {len(builds_out)} builds")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("step", choices=["uniques", "rares", "builds"])
    p.add_argument("--league", default="Covens")
    p.add_argument("--realm", default="kakao", choices=["kakao", "global"])
    p.add_argument("--limit", type=int, default=100000, help="rares: how many builds")
    a = p.parse_args()
    if a.step == "rares":
        price_rares(a.league, a.realm, a.limit)
    else:
        (price_uniques if a.step == "uniques" else price_builds)(a.league, a.realm)

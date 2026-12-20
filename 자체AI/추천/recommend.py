"""Suggestions that cost money: other unique items and support gems, with today's price.

    suggest(engine, weights, budget)   ->  {"options": [...], "rate": chaos per divine, ...}

Prices are not learned and not stored: they change by the hour. The order of work is
  1. the search (탐색/search.lua) tries what the top players of this skill use (모델/usage.json)
     and Path of Building says how much each one changes damage and toughness,
  2. only the few best are looked up on the trade site, at that moment (bridge/trade.py, Korean realm),
  3. with a budget, what costs more is marked and moved to the end.
Nothing is changed in the build; search.apply_item / search.apply_gem do that when the player picks one.

A lookup is two requests, paced by trade.py to the limits the site announces, so ten suggestions take about a minute.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
USAGE = HERE.parent / "모델" / "usage.json"
sys.path.insert(0, str(HERE.parent.parent / "bridge"))

_usage: dict | None = None


def usage() -> dict:
    global _usage
    if _usage is None:
        try:
            _usage = json.loads(USAGE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _usage = {"skills": {}, "ascs": {}, "all": {"uniques": {}}}
    return _usage


def liked_uniques(skill: str, asc: str) -> dict[str, float]:
    """The unique items worth trying for this build: what a fair share of its peers wears."""
    u, out = usage(), {}
    t = u["skills"].get(skill)
    if t and t["n"] >= 5:
        out.update({k: v for k, v in t["uniques"].items() if v >= 0.05})
    t = u["ascs"].get(asc)
    if t:
        for k, v in t["uniques"].items():
            if v >= 0.10:
                out.setdefault(k, v)
    if len(out) < 15:   # a skill with few players: add what is common among everybody
        for k, v in u["all"]["uniques"].items():
            if v >= 0.02:
                out.setdefault(k, v)
    return out


def gem_taste(skill: str) -> dict[str, float] | None:
    t = usage()["skills"].get(skill)
    return {k: v - 0.5 for k, v in t["supports"].items()} if t and t["n"] >= 5 and t.get("supports") else None


def lua(text) -> str:
    return "nil" if text is None else json.dumps(json.dumps(text))


def candidates(engine, weights=(1.0, 1.0), top: int = 10) -> dict:
    """What would raise the score, best first. No prices yet."""
    d = json.loads(engine.run("return search.describe(1)"))
    skill, asc = d["skill"], d["ascendancy"]
    gear = json.loads(engine.run(f"return search.gear_options({weights[0]}, {weights[1]}, {lua(liked_uniques(skill, asc))}, {top})"))
    if gear.get("error"):
        return {"error": gear["error"]}
    gems = json.loads(engine.run(f"return search.gem_options({weights[0]}, {weights[1]}, {lua(gem_taste(skill))}, 8)"))
    options = (gear.get("options") or []) + (gems.get("options") or [] if isinstance(gems, dict) else [])
    options.sort(key=lambda o: -o["pobPct"])
    known = usage()["skills"].get(skill, {}).get("n", 0)
    return {"skill": skill, "ascendancy": asc, "peers": known, "dps": gear.get("dps"), "ehp": gear.get("ehp"), "options": options[:top]}


def price_of(option: dict, rate: float | None, realm: str = "kakao") -> dict:
    """Ask the trade site what this suggestion costs now. Returns {"chaos": ..., "listed": ...} or {"error": ...}."""
    import trade
    if option["kind"] == "gem":
        r = None
        for name in (option["name"], option["name"] + " Support"):
            try:
                r = trade.price(base=name, realm=realm, online=False, limit=10, gem_level=option.get("level"))
                break
            except trade.TradeError as ex:
                if "not a base type" not in str(ex):
                    raise
        if r is None:
            return {"error": "거래소에 없는 젬"}
    else:
        links = option.get("links") or 0
        r = trade.price(name=option["name"], realm=realm, online=False, limit=10, min_links=6 if links >= 6 else None)
    worth = {"chaos": 1.0, "divine": rate}
    asked = [l["price"] * worth[l["currency"]] for l in r["cheapest"]
             if l.get("price") and worth.get(l.get("currency"))]
    if not asked:
        return {"listed": r.get("totalListings", 0), "error": "매물 없음"}
    # the very cheapest listings are often bait: take the middle of the five cheapest
    return {"chaos": round(statistics.median(asked[:5]), 1), "cheapest": round(asked[0], 1), "listed": r.get("totalListings", 0)}


def suggest(engine, weights=(1.0, 1.0), budget: float | None = None, say=lambda text: None, realm: str = "kakao",
            top: int = 10, stop=lambda: False, unit: str = "chaos") -> dict:
    """budget: None = no limit; unit: "chaos" or "divine" (turned into chaos at the rate asked now).
    say(text): progress for the screen. stop(): True ends the lookups early."""
    import trade
    found = candidates(engine, weights, top)
    if found.get("error") or not found["options"]:
        return found
    say(f"후보 {len(found['options'])}개를 찾았습니다. 거래소에 가격을 묻습니다 (하나에 약 5초).")
    try:
        rate = trade.currency_rate("divine", "chaos", realm=realm).get("rate")
    except trade.TradeError as ex:
        return {**found, "error": f"거래소에 연결하지 못했습니다: {ex}", "priced": False}
    found["rate"] = rate
    if budget is not None and unit == "divine":
        if not rate:
            return {**found, "error": "디바인 시세를 알 수 없어 예산을 계산하지 못했습니다. 예산을 카오스로 넣어 주세요.", "priced": False}
        budget = budget * rate
    for i, o in enumerate(found["options"]):
        if stop():
            found["note"] = "멈췄습니다. 가격을 묻지 못한 후보가 있습니다."
            break
        try:
            o["price"] = price_of(o, rate, realm)
        except trade.TradeError as ex:
            o["price"] = {"error": "거래소 응답 없음"}
            if "wait" in str(ex) or "rate limiting" in str(ex):   # the site asked us to slow down: stop asking
                found["note"] = "거래소가 잠시 기다리라고 해서 일부 가격은 묻지 못했습니다."
                break
        say(f"가격 확인 {i + 1} / {len(found['options'])}")
    for o in found["options"]:
        p = o.get("price") or {}
        o["affordable"] = None if "chaos" not in p else (budget is None or p["chaos"] <= budget)
    # within the budget first (best gain first), then the ones that cost more, then the ones without a price
    order = {True: 0, False: 1, None: 2}
    found["options"].sort(key=lambda o: (order[o["affordable"]], -o["pobPct"]))
    found["budget"], found["priced"] = budget, True
    return found

"""Suggestions that cost money: unique items, rare items and support gems, with today's price.

    suggest(engine, weights, budget)   ->  {"options": [...], "bundle": {...}, "rate": chaos per divine, ...}

Prices are not learned and not stored: they change by the hour. The order of work is
  1. the search (탐색/search.lua) tries what the top players of this skill use (모델/usage.json):
     unique items and support gems; Path of Building says how much each changes damage and toughness.
     The few best uniques are then worn for real, and each of their rolls is calculated at its lowest
     and highest value, so the player is told which number to look at ("chaos resistance 30 or more").
  2. those are looked up on the trade site at that moment (bridge/trade.py, Korean realm), with the
     recommended least rolls as search conditions.
  3. rare items: for every slot with a rare, Path of Building says how much each common modifier is
     worth to this build; the two or three that matter most become "at least" conditions of a search.
     The listings found are rebuilt in PoB and calculated: only a listing that really is better is shown.
  4. with a budget, what costs more is marked and moved to the end.
  5. a set to buy together is built step by step (search.bundle), because two changes together are not
     the sum of each alone.
Nothing is changed in the build; search.apply_item / apply_text / apply_gem do that when the player picks one.

The trade site refuses weighted searches from visitors who are not logged in ("query too complex"),
so the search uses least values and a highest price, which it accepts. trade.py keeps to the limits
the site announces; a whole run is about 25 requests and takes one to two minutes.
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

# Rare items. For each slot the trade site's category, and the modifiers worth asking for there:
# (line PoB understands, how much of it the line gives, trade filter, a decent value, name for the screen)
LIFE = ("+50 to maximum Life", 50, "pseudo.pseudo_total_life", 70, "최대 생명력 합")
ES = ("+50 to maximum Energy Shield", 50, "pseudo.pseudo_total_energy_shield", 40, "에너지 보호막 합")
RES = ("+20% to all Elemental Resistances", 60, "pseudo.pseudo_total_elemental_resistance", 60, "원소 저항 합")
CHAOS = ("+30% to Chaos Resistance", 30, "pseudo.pseudo_total_chaos_resistance", 20, "카오스 저항")
STR = ("+30 to Strength", 30, "pseudo.pseudo_total_strength", 30, "힘 합")
DEX = ("+30 to Dexterity", 30, "pseudo.pseudo_total_dexterity", 30, "민첩 합")
INT = ("+30 to Intelligence", 30, "pseudo.pseudo_total_intelligence", 30, "지능 합")
ASPD = ("10% increased Attack Speed", 10, "pseudo.pseudo_total_attack_speed", 7, "공격 속도")
CSPD = ("10% increased Cast Speed", 10, "pseudo.pseudo_total_cast_speed", 7, "시전 속도")
CMULT = ("+30% to Global Critical Strike Multiplier", 30, "pseudo.pseudo_global_critical_strike_multiplier", 20, "치명타 피해 배율")
CCHANCE = ("30% increased Global Critical Strike Chance", 30, "pseudo.pseudo_global_critical_strike_chance", 20, "치명타 확률 증가")
WED = ("30% increased Elemental Damage with Attack Skills", 30, "pseudo.pseudo_increased_elemental_damage_with_attack_skills", 20, "공격 스킬의 원소 피해 증가")
SPELL = ("30% increased Spell Damage", 30, "pseudo.pseudo_increased_spell_damage", 20, "주문 피해 증가")
SUPP = ("+10% chance to Suppress Spell Damage", 10, "explicit.stat_3680664274", 8, "주문 피해 억제 확률")
COMMON = [LIFE, ES, RES, CHAOS, STR, DEX, INT]
RARE_SLOTS = {
    "Helmet": ("armour.helmet", COMMON + [SUPP]),
    "Body Armour": ("armour.chest", COMMON + [SUPP]),
    "Gloves": ("armour.gloves", COMMON + [ASPD, SUPP]),
    "Boots": ("armour.boots", COMMON + [SUPP]),
    "Amulet": ("accessory.amulet", COMMON + [CMULT, CCHANCE, WED, SPELL]),
    "Ring 1": ("accessory.ring", COMMON + [WED, ASPD, CSPD]),
    "Ring 2": ("accessory.ring", COMMON + [WED, ASPD, CSPD]),
    "Belt": ("accessory.belt", COMMON + [WED]),
}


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


def liked_masteries(asc: str) -> dict[str, float] | None:
    """Share of the top players who chose each mastery effect: of this ascendancy when there are enough, else of all."""
    u = usage()
    t = u["ascs"].get(asc)
    if t and t["n"] >= 20 and t.get("masteries"):
        return t["masteries"]
    return u["all"].get("masteries") or None


def mastery_round(engine, weights=(1.0, 1.0)) -> dict:
    """Switch one allocated mastery to an effect that scores higher, if there is one. Costs no points."""
    asc = json.loads(engine.run("return search.describe(1)"))["ascendancy"]
    return json.loads(engine.run(f"return search.mastery_round({weights[0]}, {weights[1]}, {lua(liked_masteries(asc))})"))


def lua(value) -> str:
    return "nil" if value is None else json.dumps(json.dumps(value))


def text(value: str) -> str:
    return json.dumps(value)


def candidates(engine, weights=(1.0, 1.0), top: int = 6) -> dict:
    """Unique items and support gems that would raise the score, best first, with the real numbers. No prices yet."""
    d = json.loads(engine.run("return search.describe(1)"))
    skill, asc = d["skill"], d["ascendancy"]
    w = f"{weights[0]}, {weights[1]}"
    gear = json.loads(engine.run(f"return search.gear_options({w}, {lua(liked_uniques(skill, asc))}, {top + 4})"))
    if gear.get("error"):
        return {"error": gear["error"]}
    gems = json.loads(engine.run(f"return search.gem_options({w}, {lua(gem_taste(skill))}, 8)"))
    options = (gear.get("options") or []) + (gems.get("options") or [] if isinstance(gems, dict) else [])
    options.sort(key=lambda o: -o["pobPct"])
    kept = []
    for o in options[:top + 3]:
        if o["kind"] == "item":
            # worn for real (the quick figure leaves out skills an item grants), and what its rolls do
            real = json.loads(engine.run(f"return search.unique_details({w}, {text(o['slot'])}, {text(o['name'])})"))
            if real.get("error") or real.get("problems") or real["pobPct"] < 0.5:
                continue
            o.update({k: real[k] for k in ("pobPct", "dps", "ehp", "dpsPct", "ehpPct", "lowPct", "highPct")})
            o["rolls"] = real.get("rolls") or []
        kept.append(o)
    kept.sort(key=lambda o: -o["pobPct"])
    known = usage()["skills"].get(skill, {}).get("n", 0)
    return {"skill": skill, "ascendancy": asc, "peers": known, "dps": gear.get("dps"), "ehp": gear.get("ehp"), "options": kept[:top]}


def in_chaos(rows: list[dict], rate: float | None) -> list[float]:
    worth = {"chaos": 1.0, "divine": rate}
    return [r["price"] * worth[r["currency"]] for r in rows if r.get("price") and worth.get(r.get("currency"))]


def price_of(option: dict, rate: float | None, realm: str = "kakao") -> dict:
    """Ask the trade site what this suggestion costs now. Returns {"chaos": ..., "listed": ...} or {"error": ...}."""
    import trade
    asked_rolls = []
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
        # the rolls that matter, at least in the middle of their range (one number per line, higher is better)
        stats = []
        for roll in option.get("rolls") or []:
            if roll["ranges"] == 1 and roll["higherIsBetter"] and roll["spread"] >= 1.0 and len(stats) < 2:
                found = [h for h in trade.find_stats(roll["stat"], 5) if h["kind"] == "explicit"
                         and h["text"].replace("+#", "#").lower() == roll["stat"].replace("+#", "#").lower()]
                value = trade.NUM.search(roll["want"])
                if found and value:
                    stats.append({"stat": found[0]["id"], "min": abs(float(value.group()))})
                    asked_rolls.append(roll["want"])
        r = trade.price(name=option["name"], realm=realm, online=False, limit=10, min_links=6 if links >= 6 else None,
                        stats=stats or None)
    asked = in_chaos(r["cheapest"], rate)
    if not asked:
        return {"listed": r.get("totalListings", 0), "error": "매물 없음", "rolls": asked_rolls}
    # the very cheapest listings are often bait: take the middle of the five cheapest
    return {"chaos": round(statistics.median(asked[:5]), 1), "cheapest": round(asked[0], 1),
            "listed": r.get("totalListings", 0), "rolls": asked_rolls, "url": r.get("url")}


def item_text(item: dict, realm: str) -> str | None:
    """A listing of the trade site as PoB item text, in English whatever language the site answered in."""
    import trade
    base = trade.english_type(realm, item.get("baseType") or item.get("typeLine") or "")
    if not base:
        return None
    implicit = [trade.english_line(m) for m in item.get("implicitMods") or [] if isinstance(m, dict)]
    lines = []
    for key, mark in (("explicitMods", ""), ("fracturedMods", "{fractured}"), ("craftedMods", "{crafted}")):
        for m in item.get(key) or []:
            if isinstance(m, dict):
                line = trade.english_line(m)
                if line is None:
                    return None      # a modifier we cannot rebuild: PoB would calculate another item
                lines.append(mark + line)
    implicit = [x for x in implicit if x]
    quality = next((p["values"][0][0].strip("+%") for p in item.get("properties") or [] if p.get("type") == 6 and p.get("values")), None)
    out = ["Rarity: RARE", "Trade Listing", base]
    if quality:
        out.append(f"Quality: {quality}")
    out.append(f"Implicits: {len(implicit)}")
    return "\n".join(out + implicit + lines)


def rare_for(engine, slot: str, weights, budget: float | None, rate: float | None, realm: str = "kakao") -> dict | None:
    """The best rare for this slot the trade site has under the budget, or {"note": why none}. Two requests."""
    import trade
    category, tests = RARE_SLOTS[slot]
    w = f"{weights[0]}, {weights[1]}"
    r = json.loads(engine.run(f"return search.rare_weights({w}, {text(slot)}, {lua([{'line': t[0], 'amount': t[1]} for t in tests])})"))
    if r.get("error") or r.get("rarity") == "UNIQUE":
        return None
    # what a decent roll of each modifier would add to the score; ask for the two or three that add most
    worth = sorted(((r["weights"][i] * t[3], t) for i, t in enumerate(tests)), key=lambda x: -x[0])
    if not worth or worth[0][0] <= 0:
        return None
    need = [t for v, t in worth[:3] if v >= 0.25 * worth[0][0] and v > 0]
    query = {"status": {"option": "any"},
             "stats": [{"type": "and", "filters": [{"id": t[2], "value": {"min": t[3]}} for t in need]}],
             "filters": {"type_filters": {"filters": {"category": {"option": category}, "rarity": {"option": "nonunique"}}}}}
    if budget is not None:
        query["filters"]["trade_filters"] = {"filters": {"price": {"max": max(1, round(budget))}}}
    if (r.get("links") or 0) >= 6:
        query["filters"]["socket_filters"] = {"filters": {"links": {"min": 6}}}
    # with a budget: the most of the modifier that matters most that the money buys; without: the cheapest that qualifies
    sort = {"stat." + need[0][2]: "desc"} if budget is not None else {"price": "asc"}
    found = trade.search(query, sort, realm=realm, limit=5)
    wanted = [{"label": t[4], "min": t[3]} for t in need]
    best, tried = None, []
    for row in found["rows"]:
        cost = in_chaos([row], rate)
        made = item_text(row["item"], realm)
        if not cost or not made or (budget is not None and cost[0] > budget):
            tried.append("가격이나 옵션을 읽지 못함" if cost else "카오스·디바인이 아닌 값")
            continue
        real = json.loads(engine.run(f"return search.try_text({w}, {text(slot)}, {text(made)})"))
        if real.get("error") or real.get("problems"):
            tried.append("능력치 요구량 등이 맞지 않음" if real.get("problems") else "PoB가 읽지 못함")
            continue
        tried.append(round(real["pobPct"], 1))
        if not best or real["pobPct"] > best["pobPct"]:
            it = row["item"]
            best = {"kind": "rare", "slot": slot, "name": " ".join(x for x in (it.get("name"), it.get("typeLine")) if x),
                    "was": r.get("name"), "text": made, **{k: real[k] for k in ("pobPct", "dps", "ehp", "dpsPct", "ehpPct")},
                    "mods": [m.get("description") for key in ("implicitMods", "explicitMods", "fracturedMods", "craftedMods")
                             for m in it.get(key) or [] if isinstance(m, dict)],
                    "need": wanted, "url": found["url"], "links": r.get("links"),
                    "price": {"chaos": round(cost[0], 1), "listed": found["total"], "url": found["url"]}}
    if best and best["pobPct"] >= 0.5:
        return best
    return {"note": True, "slot": slot, "need": wanted, "listed": found["total"], "url": found["url"], "tried": tried}


def suggest(engine, weights=(1.0, 1.0), budget: float | None = None, say=lambda text: None, realm: str = "kakao",
            top: int = 5, stop=lambda: False, unit: str = "chaos", rares: bool = True) -> dict:
    """budget: None = no limit; unit: "chaos" or "divine" (turned into chaos at the rate asked now).
    say(text): progress for the screen. stop(): True ends the lookups early."""
    import trade
    say("후보를 계산하는 중")
    found = candidates(engine, weights, top)
    if found.get("error"):
        return found
    w = f"{weights[0]}, {weights[1]}"
    try:
        rate = trade.currency_rate("divine", "chaos", realm=realm).get("rate")
    except trade.TradeError as ex:
        return {**found, "error": f"거래소에 연결하지 못했습니다: {ex}", "priced": False}
    found["rate"] = rate
    if budget is not None and unit == "divine":
        if not rate:
            return {**found, "error": "디바인 시세를 알 수 없어 예산을 계산하지 못했습니다. 예산을 카오스로 넣어 주세요.", "priced": False}
        budget = budget * rate
    found["budget"], found["rareNotes"] = budget, []
    slots = [s for s in RARE_SLOTS] if rares else []
    total, done, halted = len(found["options"]) + len(slots), 0, False

    def limited(ex) -> bool:
        return "wait" in str(ex) or "rate limiting" in str(ex) or "no more questions" in str(ex)

    for o in found["options"]:
        if halted or stop():
            halted = True
            break
        done += 1
        say(f"거래소에 가격을 묻는 중 ({done} / {total})")
        try:
            o["price"] = price_of(o, rate, realm)
        except trade.TradeError as ex:
            o["price"] = {"error": "거래소 응답 없음"}
            if limited(ex):   # the site asked us to slow down: stop asking
                found["note"] = "거래소가 잠시 기다리라고 해서 일부는 묻지 못했습니다. 몇 분 뒤에 다시 해 주세요."
                halted = True
    for slot in slots:
        if halted or stop():
            halted = True
            break
        done += 1
        say(f"희귀 아이템을 찾는 중: {slot} ({done} / {total})")
        try:
            r = rare_for(engine, slot, weights, budget, rate, realm)
        except trade.TradeError as ex:
            if limited(ex):
                found["note"] = "거래소가 잠시 기다리라고 해서 일부는 묻지 못했습니다. 몇 분 뒤에 다시 해 주세요."
                halted = True
            continue
        if r and r.get("note"):
            found["rareNotes"].append(r)
        elif r:
            found["options"].append(r)
    if halted and "note" not in found:
        found["note"] = "멈췄습니다. 묻지 못한 것이 있습니다."
    for o in found["options"]:
        p = o.get("price") or {}
        o["affordable"] = None if "chaos" not in p else (budget is None or p["chaos"] <= budget)
    # within the budget first (best gain first), then the ones that cost more, then the ones without a price
    order = {True: 0, False: 1, None: 2}
    found["options"].sort(key=lambda o: (order[o["affordable"]], -o["pobPct"]))
    # a set to buy together, built one step at a time with everything recalculated after each step
    buyable = [{"kind": "gem" if o["kind"] == "gem" else "item", "slot": o.get("slot"), "name": o["name"], "was": o.get("was"),
                "text": o.get("text"), "chaos": (o.get("price") or {}).get("chaos")} for o in found["options"]]
    if sum(1 for b in buyable if b["chaos"] is not None) >= 2:
        say("같이 살 묶음을 계산하는 중")
        b = json.loads(engine.run(f"return search.bundle({w}, {lua(buyable)}, {'nil' if budget is None else budget})"))
        if not b.get("error") and len(b.get("steps") or []) >= 2:
            found["bundle"] = b
    found["priced"] = True
    return found

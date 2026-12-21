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
     Attack weapons are searched by their own damage (more than the weapon worn), the weakest rare jewel
     and the utility flasks that are switched on by their modifiers.
  4. with a budget, what costs more is marked and moved to the end.
  5. a set to buy together is built step by step (search.bundle), because two changes together are not
     the sum of each alone.
Nothing is changed in the build; search.apply_item / apply_text / apply_gem do that when the player picks one.

The trade site refuses weighted searches from visitors who are not logged in ("query too complex"),
so the search uses least values and a highest price, which it accepts. trade.py keeps to the limits
the site announces; a whole run is up to about 20 searches and takes two to six minutes, fewer when the
caller names the parts it wants (suggest(parts=...)).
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


def T(line: str, amount: float, decent: float) -> tuple:
    """A test modifier whose trade filter and Korean wording are looked up from the site's own list."""
    return (line, amount, None, decent, None)


# Weapons. An attack build lives on the weapon's own damage, which the site can search and sort by
# (physical DPS, elemental DPS); a caster's weapon is a carrier of modifiers like any other item.
W_PHYS = ("Adds 40 to 80 Physical Damage", 1, "weapon:pdps", 1, "물리 DPS")
W_ELE = ("Adds 40 to 80 Fire Damage", 1, "weapon:edps", 1, "원소 DPS")
WEAPON_TESTS = [W_PHYS, W_ELE, SPELL, CSPD, CMULT,
                ("80% increased Fire Damage", 80, "pseudo.pseudo_increased_fire_damage", 50, None),
                ("80% increased Cold Damage", 80, "pseudo.pseudo_increased_cold_damage", 50, None),
                ("80% increased Lightning Damage", 80, "pseudo.pseudo_increased_lightning_damage", 50, None),
                T("60% increased Chaos Damage", 60, 40), T("+30% to Damage over Time Multiplier", 30, 20),
                T("+1 to Level of all Spell Skill Gems", 1, 1), T("+1 to Level of all Fire Spell Skill Gems", 1, 1),
                T("+1 to Level of all Cold Spell Skill Gems", 1, 1), T("+1 to Level of all Lightning Spell Skill Gems", 1, 1),
                T("+1 to Level of all Physical Spell Skill Gems", 1, 1), T("+1 to Level of all Chaos Spell Skill Gems", 1, 1),
                T("Minions deal 60% increased Damage", 60, 40), T("+1 to Level of all Minion Skill Gems", 1, 1)]
# PoB's name of the weapon kind -> the site's category (when damage is wanted, when modifiers are wanted)
WEAPON_KINDS = {"Bow": "weapon.bow", "Claw": "weapon.claw", "Wand": "weapon.wand", "Sceptre": "weapon.sceptre",
                "Dagger": ("weapon.dagger", "weapon.runedagger"), "Staff": ("weapon.warstaff", "weapon.staff"),
                "One Handed Axe": "weapon.oneaxe", "One Handed Mace": "weapon.onemace", "One Handed Sword": "weapon.onesword",
                "Two Handed Axe": "weapon.twoaxe", "Two Handed Mace": "weapon.twomace", "Two Handed Sword": "weapon.twosword"}
WEAPON_PROP = {"pdps": "물리 DPS", "edps": "원소 DPS", "dps": "DPS"}
OFFHAND = {"Shield": ("armour.shield", COMMON + [SUPP, SPELL]), "Quiver": ("armour.quiver", COMMON + [WED, CMULT, CCHANCE, ASPD])}
JEWEL_TESTS = [T("7% increased maximum Life", 7, 5), T("8% increased maximum Energy Shield", 8, 6),
               T("+15% to Global Critical Strike Multiplier", 15, 12), T("+15% to Critical Strike Multiplier for Spell Damage", 15, 12),
               T("+15% to Critical Strike Multiplier with Elemental Skills", 15, 12), T("12% increased Global Critical Strike Chance", 12, 10),
               T("5% increased Attack Speed", 5, 4), T("4% increased Cast Speed", 4, 3), T("12% increased Damage", 12, 10),
               ("12% increased Spell Damage", 12, "explicit.stat_2974417149", 10, None), T("16% increased Physical Damage", 16, 14),
               ("16% increased Fire Damage", 16, "explicit.stat_3962278098", 14, None), ("16% increased Cold Damage", 16, "explicit.stat_3291658075", 14, None),
               ("16% increased Lightning Damage", 16, "explicit.stat_2231156303", 14, None), T("16% increased Chaos Damage", 16, 14),
               T("16% increased Damage over Time", 16, 14), T("Minions deal 16% increased Damage", 16, 14),
               T("12% increased Area Damage", 12, 10), T("12% increased Projectile Damage", 12, 10),
               T("+10% to all Elemental Resistances", 10, 8), T("+13% to Chaos Resistance", 13, 9)]
ABYSS_TESTS = [T("+40 to maximum Life", 40, 30), T("+35 to maximum Energy Shield", 35, 25), T("+13% to Chaos Resistance", 13, 9)]
# Flask suffixes that the trade site really has listings for (checked 2026-12-21; attack and cast speed
# "during Effect" have a filter but not one listing)
FLASK_TESTS = [T("60% increased Critical Strike Chance during Effect", 60, 45), T("60% increased Armour during Effect", 60, 50),
               T("60% increased Evasion Rating during Effect", 60, 50), T("60% reduced Effect of Curses on you during Effect", 60, 50)]
PARTS = ("unique", "gear", "weapon", "jewel", "cluster", "flask")   # what a run can look for; "unique" is unique items and support gems
LOOK = 10   # listings of one search that are rebuilt and calculated in PoB (the site hands out ten per request)
_filters: dict[str, str | None] = {}


def resolve(test: tuple, realm: str) -> dict | None:
    """A test with its trade filter and the words for the screen; None when the site has no such filter."""
    import trade
    line, amount, stat, decent, label = test
    if stat is None:
        if line not in _filters:
            q = trade.NUM.sub("#", line).replace("+#", "#").lower()
            hits = [h for h in trade.find_stats(line, 8) if h["kind"] == "explicit" and h["text"].replace("+#", "#").lower() == q]
            _filters[line] = hits[0]["id"] if hits else None
        stat = _filters[line]
        if stat is None:
            return None
    if label is None and not stat.startswith("weapon:"):
        words = trade.local_stat(realm, stat)
        show = words.replace("#", f"{decent:g}") + " 이상" if words and "#" in words else f"{line} ({decent:g} 이상)"
    else:
        show = f"{label} {decent:g} 이상"
    return {"line": line, "amount": amount, "stat": stat, "min": decent, "label": label or show, "show": show}


# the other half of a flask prefix or the price of one: not something to go looking for
FLASK_DOWNSIDES = ("#% reduced Duration", "#% less Duration", "Gains no Charges during Effect", "#% reduced Amount Recovered",
                   "#% reduced Recovery rate", "#% increased Charges per use", "#% reduced effect")


def flask_advice(engine, asc: str) -> dict | None:
    """What the top players carry in their flask slots and this build does not. PoB puts no number on a life
    flask or on immunity to bleeding, so this is a comparison with other players, not a calculation."""
    import re
    u = usage()
    t = (u["ascs"].get(asc) or {}).get("flasks")
    scope = asc
    if not t or t["n"] < 20:
        t, scope = u["all"].get("flasks"), None
    if not t:
        return None
    own = json.loads(engine.run("return search.flasks()"))["flasks"]
    kinds = {f["kind"] for f in own}
    lines = {re.sub(r"\d+(?:\.\d+)?", "#", x) for f in own for x in f["lines"]}
    mods = sorted(((v[0], v[1]) for k, v in t["mods"].items() if v[0] >= 0.25 and k not in lines and k not in FLASK_DOWNSIDES), reverse=True)
    missing = sorted(((share, k) for k, share in t["kinds"].items() if share >= 0.3 and k not in kinds), reverse=True)
    if not mods and not missing:
        return None
    return {"n": t["n"], "scope": scope, "carried": len(own),
            "mods": [{"line": line, "share": share} for share, line in mods[:5]],
            "kinds": [{"name": k, "share": share} for share, k in missing[:3]]}


def rare_plan(engine, parts) -> list[dict]:
    """The slots to look for a rare (or magic) replacement in: each with the site's category and the modifiers to weigh."""
    slots = json.loads(engine.run("return search.rare_slots()"))["slots"]
    plan, jewels, flask = [], [], 0
    for row in slots:
        kind = row["kind"]
        if kind == "flask":
            flask += 1
            row.update(tests=FLASK_TESTS, category=None, sameBase=True, most=1, slotLabel=f"플라스크 {row['slot'][-1]}", tag="마법")
        elif kind == "gear" and row["slot"] in RARE_SLOTS:
            row["category"], row["tests"] = RARE_SLOTS[row["slot"]]
        elif kind == "weapon" and row["type"] in WEAPON_KINDS:
            row.update(category=WEAPON_KINDS[row["type"]], tests=WEAPON_TESTS)
        elif kind == "offhand" and row["type"] in OFFHAND:
            row["category"], row["tests"] = OFFHAND[row["type"]]
            kind = row["kind"] = "weapon"   # asked for together with the weapons
        elif kind == "jewel":
            abyss = row.get("subType") == "Abyss"
            row.update(category="jewel.abyss" if abyss else "jewel.base", tests=ABYSS_TESTS if abyss else JEWEL_TESTS, most=2, slotLabel="주얼")
            jewels.append(row)
            continue
        else:
            continue
        if kind in parts:
            plan.append(row)
    if jewels and "jewel" in parts:
        # rare jewels are much alike and there can be eight of them: look for a better one than the weakest
        plan.append(min(jewels, key=lambda r: r.get("keep") or 1))
    order = {"gear": 0, "weapon": 1, "jewel": 2, "flask": 3}
    return sorted(plan, key=lambda r: order[r["kind"]])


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
    """Switch one allocated mastery to an effect that scores higher, if there is one (costs no points); else take a
    mastery the tree does not have, for its least useful single point ("new": True, "removedNode")."""
    asc = json.loads(engine.run("return search.describe(1)"))["ascendancy"]
    liked = lua(liked_masteries(asc))
    r = json.loads(engine.run(f"return search.mastery_round({weights[0]}, {weights[1]}, {liked})"))
    if not r.get("improved") and not r.get("error") and engine.run("return tostring(search.mastery_add ~= nil)") == "true":
        # none of the masteries it has can be bettered: is one it does not have worth a point?
        r = json.loads(engine.run(f"return search.mastery_add({weights[0]}, {weights[1]}, {liked})"))
    return r


def lua(value) -> str:
    return "nil" if value is None else json.dumps(json.dumps(value))


def text(value: str) -> str:
    return json.dumps(value)


def candidates(engine, weights=(1.0, 1.0), top: int = 6, uniques: bool = True) -> dict:
    """Unique items and support gems that would raise the score, best first, with the real numbers. No prices yet."""
    d = json.loads(engine.run("return search.describe(1)"))
    skill, asc = d["skill"], d["ascendancy"]
    w = f"{weights[0]}, {weights[1]}"
    known = usage()["skills"].get(skill, {}).get("n", 0)
    if not uniques:
        return {"skill": skill, "ascendancy": asc, "peers": known, "dps": d.get("dps"), "ehp": d.get("ehp"), "options": []}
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
    return {"skill": skill, "ascendancy": asc, "peers": known, "dps": gear.get("dps"), "ehp": gear.get("ehp"), "options": kept[:top]}


def site_words(description: str | None) -> str:
    """A modifier as the site prints it, without the site's link marks ("[tag|words]" -> "words")."""
    import re
    return re.sub(r"\[(?:[^\]|]*\|)?([^\]]*)\]", r"\1", description or "")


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


def rare_for(engine, row: dict, weights, budget: float | None, rate: float | None, realm: str = "kakao") -> dict | None:
    """The best replacement for this slot the trade site has under the budget, or {"note": why none}. Two requests.
    row: one entry of rare_plan()."""
    import math
    import trade
    slot = row["slot"]
    tests = [t for t in (resolve(t, realm) for t in row["tests"]) if t]
    w = f"{weights[0]}, {weights[1]}"
    r = json.loads(engine.run(f"return search.rare_weights({w}, {text(slot)}, {lua([{'line': t['line'], 'amount': t['amount']} for t in tests])})"))
    if r.get("error") or r.get("rarity") == "UNIQUE":
        return None
    # what a decent roll of each modifier would add to the score; ask for the two or three that add most
    worth = sorted(((r["weights"][i] * t["min"], t) for i, t in enumerate(tests)), key=lambda x: -x[0])
    if not worth or worth[0][0] <= 0:
        return None
    category = row.get("category")
    filters = {"type_filters": {"filters": {"rarity": {"option": "nonunique"}}}}
    query = {"status": {"option": "any"}, "filters": filters}
    if worth[0][1]["stat"].startswith("weapon:"):
        # an attack weapon: more damage of the kind the build uses than the weapon it has now
        own = {t["stat"]: v for v, t in worth if t["stat"].startswith("weapon:")}
        phys, ele = own.get("weapon:pdps", 0), own.get("weapon:edps", 0)
        prop = "pdps" if phys >= 2 * ele else "edps" if ele >= 2 * phys else "dps"
        least = math.ceil((row.get(prop) or 0) * 1.05) or 1
        filters["weapon_filters"] = {"filters": {prop: {"min": least}}}
        wanted = [{"label": WEAPON_PROP[prop], "min": least, "show": f"{WEAPON_PROP[prop]} {least} 이상 (지금 무기 {round(row.get(prop) or 0)})"}]
        order = {prop: "desc"}
        if isinstance(category, tuple):
            category = category[0]
    else:
        ranked = [(v, t) for v, t in worth if not t["stat"].startswith("weapon:")]
        # a jewel has room for four modifiers and a flask for two: fewer conditions there, or nothing is found
        need = [t for v, t in ranked[:row.get("most", 3)] if v >= 0.25 * ranked[0][0] and v > 0]
        query["stats"] = [{"type": "and", "filters": [{"id": t["stat"], "value": {"min": t["min"]}} for t in need]}]
        wanted = [{"label": t["label"], "min": t["min"], "show": t["show"]} for t in need]
        order = {"stat." + need[0]["stat"]: "desc"}
        if isinstance(category, tuple):
            category = category[1]
    if category:
        filters["type_filters"]["filters"]["category"] = {"option": category}
    if row.get("sameBase"):   # a flask stays the flask it is: only its modifiers are looked for
        local = trade.local_type(realm, row["base"])
        if not local:
            return None
        query["type"] = local
    if budget is not None:
        filters["trade_filters"] = {"filters": {"price": {"max": max(1, round(budget))}}}
    if (r.get("links") or 0) >= 6:
        filters["socket_filters"] = {"filters": {"links": {"min": 6}}}
    # with a budget: the most of what matters most that the money buys; without: the cheapest that qualifies
    found = trade.search(query, order if budget is not None else {"price": "asc"}, realm=realm, limit=LOOK)
    # nothing has all of them together: ask for one condition fewer, the least valuable one first
    while not found["total"] and len(query.get("stats", [{}])[0].get("filters") or []) > 1:
        query["stats"][0]["filters"].pop()
        wanted.pop()
        found = trade.search(query, order if budget is not None else {"price": "asc"}, realm=realm, limit=LOOK)
    best, tried = None, []
    shown = {k: row[k] for k in ("slotLabel", "tag") if row.get(k)}
    for listing in found["rows"]:
        cost = in_chaos([listing], rate)
        made = item_text(listing["item"], realm)
        if not cost or not made or (budget is not None and cost[0] > budget):
            tried.append("가격이나 옵션을 읽지 못함" if cost else "카오스·디바인이 아닌 값")
            continue
        real = json.loads(engine.run(f"return search.try_text({w}, {text(slot)}, {text(made)})"))
        if real.get("error") or real.get("problems"):
            tried.append("능력치 요구량 등이 맞지 않음" if real.get("problems") else "PoB가 읽지 못함")
            continue
        tried.append(round(real["pobPct"], 1))
        if not best or real["pobPct"] > best["pobPct"]:
            it = listing["item"]
            best = {"kind": "rare", "slot": slot, "name": " ".join(x for x in (it.get("name"), it.get("typeLine")) if x),
                    "was": r.get("name"), "text": made, **{k: real[k] for k in ("pobPct", "dps", "ehp", "dpsPct", "ehpPct")},
                    "mods": [site_words(m.get("description")) for key in ("implicitMods", "explicitMods", "fracturedMods", "craftedMods")
                             for m in it.get(key) or [] if isinstance(m, dict)],
                    "need": wanted, "url": found["url"], "links": r.get("links"), "flask": row.get("kind") == "flask", **shown,
                    "price": {"chaos": round(cost[0], 1), "listed": found["total"], "url": found["url"]}}
    if best and best["pobPct"] >= 0.5:
        return best
    return {"note": True, "slot": slot, "need": wanted, "listed": found["total"], "url": found["url"], "tried": tried, **shown}


def cluster_for(engine, jewel: dict, weights, budget: float | None, rate: float | None, realm: str = "kakao") -> dict | None:
    """jewel: one entry of search.cluster_options() with a "best" swap of one notable. Asks the trade site for a
    cluster jewel of the same kind and size with the new notable and the ones that stay, and calculates the listings."""
    import re
    import trade
    best, raw, w = jewel["best"], jewel["raw"], f"{weights[0]}, {weights[1]}"
    grant = "\n".join(jewel["enchant"])
    kinds = trade.stat_ids("Added Small Passive Skills grant: ", "enchant")
    kind = kinds.get(grant) or next((i for t, i in kinds.items() if t.strip() == grant.strip()), None)
    notable = trade.stat_ids("1 Added Passive Skill is ")
    keep = [n for n in jewel["notables"] if n != best["was"]]
    if not kind or f"1 Added Passive Skill is {best['now']}" not in notable:
        return None
    sockets = re.search(r"(\d+) Added Passive Skills? (?:is|are) (?:a )?Jewel Sockets?", raw)
    sockets = int(sockets.group(1)) if sockets else 0
    words = lambda i, n=None: (trade.local_stat(realm, i) or trade.stat_text(i) or i).replace("#", str(n) if n is not None else "#")
    stat, option = kind.split("|")
    filters = [{"id": stat, "value": {"option": int(option)}},
               {"id": "enchant.stat_3086156145", "value": {"min": jewel["nodes"], "max": jewel["nodes"]}}]
    wanted = [{"show": words(kind).replace("\n", " / ")}, {"show": words("enchant.stat_3086156145", jewel["nodes"])}]
    if sockets:
        filters.append({"id": "enchant.stat_4079888060", "value": {"min": sockets, "max": sockets}})
        wanted.append({"show": words("enchant.stat_4079888060", sockets)})
    for name in [best["now"]] + keep:   # the new notable first: when nothing has them all, the last ones are let go
        i = notable.get(f"1 Added Passive Skill is {name}")
        if i:
            filters.append({"id": i})
            wanted.append({"show": words(i)})
    least = len(filters) - len(keep)    # never searched without the kind, the size and the new notable
    query = {"status": {"option": "any"}, "stats": [{"type": "and", "filters": filters}],
             "filters": {"type_filters": {"filters": {"category": {"option": "jewel.cluster"}, "rarity": {"option": "nonunique"}}}}}
    if budget is not None:
        query["filters"]["trade_filters"] = {"filters": {"price": {"max": max(1, round(budget))}}}
    found = trade.search(query, {"price": "asc"}, realm=realm, limit=LOOK)
    while not found["total"] and len(filters) > least:
        filters.pop()
        wanted.pop()
        found = trade.search(query, {"price": "asc"}, realm=realm, limit=LOOK)
    # the jewel as PoB reads it: its own kind, size and sockets (the search asked for the same), the listing's modifiers
    head, rows, i = [], raw.split("\n"), 0
    while i < len(rows):
        row = rows[i]
        if row.startswith("Implicits:"):
            n = int(row.split(":")[1])
            head += rows[i:i + 1 + n]
            break
        if not row.startswith(("Prefix:", "Suffix:", "Unique ID:", "Crafted:", "Item Level:")):
            head.append("Trade Listing" if i == 1 else row)
        i += 1
    hint = {"was": best["was"], "now": best["now"], "pobPct": best["pobPct"]}
    top, tried = None, []
    for listing in found["rows"]:
        it, cost = listing["item"], in_chaos([listing], rate)
        lines = [trade.english_line(m) for key in ("explicitMods", "fracturedMods", "craftedMods") for m in it.get(key) or [] if isinstance(m, dict)]
        has_socket = any("4079888060" in (m.get("hash") or "") for m in it.get("enchantMods") or [] if isinstance(m, dict))
        if not cost or None in lines or (budget is not None and cost[0] > budget) or (not sockets and has_socket):
            tried.append("가격이나 옵션을 읽지 못함" if cost else "카오스·디바인이 아닌 값")
            continue
        made = "\n".join(head + lines)
        real = json.loads(engine.run(f"return search.try_text({w}, {text(jewel['slot'])}, {text(made)})"))
        if real.get("error") or real.get("problems"):
            tried.append("PoB가 읽지 못함")
            continue
        tried.append(round(real["pobPct"], 1))
        if not top or real["pobPct"] > top["pobPct"]:
            top = {"kind": "rare", "slot": jewel["slot"], "slotLabel": "군 주얼", "name": " ".join(x for x in (it.get("name"), it.get("typeLine")) if x),
                   "was": jewel["name"], "text": made, **{k: real[k] for k in ("pobPct", "dps", "ehp", "dpsPct", "ehpPct")},
                   "mods": [site_words(m.get("description")) for key in ("explicitMods", "fracturedMods", "craftedMods") for m in it.get(key) or [] if isinstance(m, dict)],
                   "need": wanted, "url": found["url"], "hint": hint,
                   "price": {"chaos": round(cost[0], 1), "listed": found["total"], "url": found["url"]}}
    if top and top["pobPct"] >= 0.5:
        return top
    return {"note": True, "slot": jewel["slot"], "slotLabel": "군 주얼", "need": wanted, "listed": found["total"], "url": found["url"],
            "tried": tried, "hint": hint}


def suggest(engine, weights=(1.0, 1.0), budget: float | None = None, say=lambda text: None, realm: str = "kakao",
            top: int = 5, stop=lambda: False, unit: str = "chaos", parts=None) -> dict:
    """budget: None = no limit; unit: "chaos" or "divine" (turned into chaos at the rate asked now).
    parts: what to look for, any of PARTS; None = everything. Fewer parts, fewer questions to the trade site.
    say(text): progress for the screen. stop(): True ends the lookups early."""
    import trade
    parts = set(parts or PARTS) & set(PARTS) or set(PARTS)
    say("후보를 계산하는 중")
    found = candidates(engine, weights, top, uniques="unique" in parts)
    if found.get("error"):
        return found
    w = f"{weights[0]}, {weights[1]}"
    try:
        rate = trade.currency_rate("divine", "chaos", realm=realm).get("rate")
    except trade.TradeError as ex:
        wait = trade.NUM.search(str(ex)) if "no more questions" in str(ex) else None
        if wait:
            return {**found, "error": f"거래소가 잠시 기다리라고 합니다. {wait.group()}초쯤 뒤에 다시 해 주세요.", "priced": False}
        return {**found, "error": f"거래소에 연결하지 못했습니다: {ex}", "priced": False}
    found["rate"] = rate
    if budget is not None and unit == "divine":
        if not rate:
            return {**found, "error": "디바인 시세를 알 수 없어 예산을 계산하지 못했습니다. 예산을 카오스로 넣어 주세요.", "priced": False}
        budget = budget * rate
    found["budget"], found["rareNotes"] = budget, []
    slots = rare_plan(engine, parts)
    found["parts"] = sorted(parts)
    if "flask" in parts:
        advice = flask_advice(engine, found["ascendancy"])
        if advice:
            found["flaskAdvice"] = advice
    clusters = []
    if "cluster" in parts and engine.run("return tostring(search.cluster_options ~= nil)") == "true":
        say("군 주얼의 주요 노드를 바꿔 보는 중")
        c = json.loads(engine.run(f"return search.cluster_options({w}, 3)"))
        clusters = [j for j in c.get("jewels") or [] if j.get("best")]
        # two jewels of the same kind with the same notables get the same answer: ask once
        seen = set()
        clusters = [j for j in clusters if not ((key := (j["skill"], j["nodes"], tuple(j["notables"]))) in seen or seen.add(key))]
    total, done, halted = len(found["options"]) + len(slots) + len(clusters), 0, False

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
    for row in slots:
        if halted or stop():
            halted = True
            break
        done += 1
        say(f"거래소에서 더 좋은 매물을 찾는 중 ({done} / {total})")
        try:
            r = rare_for(engine, row, weights, budget, rate, realm)
        except trade.TradeError as ex:
            if limited(ex):
                found["note"] = "거래소가 잠시 기다리라고 해서 일부는 묻지 못했습니다. 몇 분 뒤에 다시 해 주세요."
                halted = True
            continue
        if r and r.get("note"):
            found["rareNotes"].append(r)
        elif r:
            found["options"].append(r)
    for jewel in clusters:
        if halted or stop():
            halted = True
            break
        done += 1
        say(f"거래소에서 군 주얼을 찾는 중 ({done} / {total})")
        try:
            r = cluster_for(engine, jewel, weights, budget, rate, realm)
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

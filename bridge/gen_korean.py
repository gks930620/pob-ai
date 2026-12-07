"""Build the English -> Korean dictionary PoB uses in Korean mode.

    python bridge/gen_korean.py

The official Korean wording comes from the game's own public pages (the Korean
trade site data and passive tree), paired with the English originals by id.
The result is written to bridge/generated/ko.lua on this PC and is not part of
the repository. Labels of PoB's own interface are in ko_ui.lua.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from collections import Counter
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent / "generated"
EN = "https://www.pathofexile.com"
KR = "https://poe.kakaogames.com"
AGENT = "Mozilla/5.0 (pob-bridge dictionary builder)"

NUM = re.compile(r"\d+(?:\.\d+)?")
SLOT = re.compile(r"#|\d+(?:\.\d+)?")
HOLE = re.compile(r"\{(\d+)(?::[^}]*)?\}")
MARK = re.compile(r"\[(?:[^\]|]*\|)?([^\]|]*)\]")  # [Tag|shown text] in the game files
REPOE = "https://repoe-fork.github.io"
STAT_FILES = ["skill", "active_skill_gem", "support_gem", "aura_skill", "banner_aura_skill", "beam_skill", "brand_skill",
              "buff_skill", "curse_skill", "debuff_skill", "minion_attack_skill", "minion_skill", "minion_spell_damage_skill",
              "minion_spell_skill", "offering_skill", "secondary_debuff_skill", "single_minion_spell_skill",
              "variable_duration_skill", "passive_skill", "tincture", "graft"]


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def trade(base: str, name: str) -> list:
    return json.loads(fetch(f"{base}/api/trade/data/{name}"))["result"]


def tree(base: str) -> dict:
    page = fetch(f"{base}/passive-skill-tree")
    start = page.index("var passiveSkillTreeData")
    start = page.index("{", start)
    return json.JSONDecoder().raw_decode(page, start)[0]


class Dictionary:
    def __init__(self) -> None:
        self.exact: dict[str, str] = {}
        self.votes: dict[str, Counter] = {}  # pattern -> how often each Korean wording was seen

    def add_name(self, en: str, kr: str) -> None:
        en, kr = (en or "").strip(), (kr or "").strip()
        if en and kr and en != kr and not NUM.search(en):
            self.exact.setdefault(en, kr)

    def add_text(self, en: str, kr: str) -> None:
        """Whole sentences such as gem descriptions (looked up before PoB wraps them)."""
        en, kr = " ".join(en.split()), " ".join(kr.split())
        if en and kr and en != kr:
            self.exact.setdefault(en, kr)

    def add_line(self, en: str, kr: str, order: str = "") -> None:
        """order: for each "#" of the Korean line, which English value it shows (1-based digits);
        empty when the values come in the same order."""
        en, kr = en.strip(), kr.strip()
        if not en or not kr or en == kr:
            return
        if not SLOT.search(en):
            if "#" not in kr:
                self.exact.setdefault(en, kr)
            return
        en_slots, kr_slots = SLOT.findall(en), SLOT.findall(kr)
        holes = [i for i, s in enumerate(en_slots) if s == "#"]
        if len(holes) != kr_slots.count("#"):
            return  # the two languages disagree on the number of values: skip
        # Which English slot each Korean slot shows. A number written out in both languages
        # ("per 10 Mana" / "마나 10당") is a value too, so other amounts translate as well.
        variable, source, nth = set(holes), [], 0
        for s in kr_slots:
            if s == "#":
                pick = int(order[nth]) - 1 if order else nth
                source.append(holes[pick] if pick < len(holes) else None)
                nth += 1
            else:
                same = [i for i, e in enumerate(en_slots) if e == s]
                if len(same) == 1 and kr_slots.count(s) == 1:
                    source.append(same[0])
                    variable.add(same[0])
                else:
                    source.append(-1)  # stays as written
        if None in source:
            return
        ranks = {slot: n + 1 for n, slot in enumerate(sorted(variable))}
        if len(ranks) > 9:
            return
        slots = iter(source)
        kr = SLOT.sub(lambda m: m.group(0) if next(slots) == -1 else "#", kr)
        shown = [ranks[i] for i in source if i != -1]
        order = "" if shown == list(range(1, len(shown) + 1)) else "".join(map(str, shown))
        mask = "".join("v" if i in variable else "l" for i in range(len(en_slots)))
        fixed = ",".join(e for i, e in enumerate(en_slots) if i not in variable)  # numbers that must match
        self.votes.setdefault(SLOT.sub("#", en), Counter())[(kr, mask, order, fixed)] += 1

    @property
    def tmpl(self) -> dict[str, tuple[str, str, str, str]]:
        # the same English line can have several Korean wordings: use the usual one
        out = {}
        for k, c in self.votes.items():
            # wordings that keep the most values variable first, then the most frequent
            most = max(x[1].count("v") for x in c)
            out[k] = max((x for x in c if x[1].count("v") == most), key=lambda x: c[x])
        return out

    def add_game_text(self, en: str, kr: str, formats: list[str]) -> None:
        """A stat description from the game files: values are written {0}, {1}, ..."""
        en, kr = MARK.sub(r"\1", en), MARK.sub(r"\1", kr)
        en_lines, kr_lines = en.split("\n"), kr.split("\n")
        if len(en_lines) != len(kr_lines):
            return
        for e, k in zip(en_lines, kr_lines):
            e_idx, k_idx = HOLE.findall(e), HOLE.findall(k)
            if sorted(e_idx) != sorted(k_idx) or len(set(e_idx)) != len(e_idx) or len(e_idx) > 9:
                continue
            fill = lambda m: (formats[int(m.group(1))] if int(m.group(1)) < len(formats) else "#").replace("ignore", "#")
            order = "".join(str(e_idx.index(i) + 1) for i in k_idx)
            if order == "".join(str(n + 1) for n in range(len(k_idx))):
                order = ""
            self.add_line(HOLE.sub(fill, e), HOLE.sub(fill, k), order)

    def add_stat(self, en: str, kr: str) -> None:
        en_lines, kr_lines = en.split("\n"), kr.split("\n")
        pairs = list(zip(en_lines, kr_lines)) if len(en_lines) == len(kr_lines) else []
        for e, k in pairs:
            # "(Local)", "(Tier 1)" and similar notes are trade-site additions
            e2, k2 = re.sub(r"\s*\([^()#]*\)\s*$", "", e), re.sub(r"\s*\([^()#]*\)\s*$", "", k)
            self.add_line(e, k)
            if e2 != e:
                self.add_line(e2, k2)
            for a, b, c, d in (("increased", "reduced", "증가", "감소"), ("reduced", "increased", "감소", "증가"),
                               ("more", "less", "증폭", "감폭"), ("less", "more", "감폭", "증폭")):
                if re.search(rf"\b{a}\b", e2) and c in k2:
                    self.add_line(re.sub(rf"\b{a}\b", b, e2, count=1), k2.replace(c, d, 1))


def align(en: list, kr: list) -> list[tuple[dict, dict]]:
    """Item lists have no ids and pair up by position. When one side has a few
    extra entries, drop them at the point where base type names stop agreeing."""
    if len(en) == len(kr):
        return list(zip(en, kr))
    longer, shorter, swap = (en, kr, False) if len(en) > len(kr) else (kr, en, True)
    if len(longer) - len(shorter) != 1:
        return []

    def conflicts(skip: int) -> int:
        seen: dict[str, str] = {}
        bad = 0
        rest = longer[:skip] + longer[skip + 1:]
        for a, b in zip(rest, shorter):
            if ("name" in a) != ("name" in b):
                bad += 5
            x, y = (b, a) if swap else (a, b)
            if seen.setdefault(x["type"], y["type"]) != y["type"]:
                bad += 1
        return bad

    scores = [conflicts(i) for i in range(len(longer))]
    best = min(scores)
    lo = scores.index(best)
    hi = len(scores) - 1 - scores[::-1].index(best)
    # entries between lo and hi cannot be told apart: leave them untranslated
    pairs = list(zip(longer[:lo], shorter[:lo])) + list(zip(longer[hi + 1:], shorter[hi:]))
    return [(b, a) if swap else (a, b) for a, b in pairs]


def build() -> Dictionary:
    d = Dictionary()

    kr_stats = {e["id"]: e["text"] for g in trade(KR, "stats") for e in g["entries"]}
    for g in trade(EN, "stats"):
        for e in g["entries"]:
            if e["id"] in kr_stats:
                d.add_stat(e["text"], kr_stats[e["id"]])

    kr_items = {g["id"]: g["entries"] for g in trade(KR, "items")}
    for g in trade(EN, "items"):
        for a, b in align(g["entries"], kr_items.get(g["id"], [])):
            d.add_name(a.get("type"), b.get("type"))
            if a.get("name"):
                d.add_name(a["name"], b.get("name"))
            if g["id"] == "gem" and a["type"].endswith(" Support"):
                # PoB lists support gems without the word "Support"
                d.add_name(a["type"][:-8], re.sub(r"\s*보조$", "", b["type"]))

    kr_static = {g["id"]: {e["id"]: e["text"] for e in g["entries"]} for g in trade(KR, "static")}
    for g in trade(EN, "static"):
        for e in g["entries"]:
            d.add_name(e.get("text"), kr_static.get(g["id"], {}).get(e["id"]))

    en_tree, kr_tree = tree(EN), tree(KR)
    for nid, a in en_tree["nodes"].items():
        b = kr_tree["nodes"].get(nid)
        if not b:
            continue
        d.add_name(a.get("name"), b.get("name"))
        for key in ("stats", "reminderText"):
            xs, ys = a.get(key) or [], b.get(key) or []
            if len(xs) == len(ys):
                for x, y in zip(xs, ys):
                    d.add_stat(x, y)
        kr_effects = {m["effect"]: m for m in b.get("masteryEffects") or []}
        for m in a.get("masteryEffects") or []:
            other = kr_effects.get(m["effect"])
            if other and len(other["stats"]) == len(m["stats"]):
                for x, y in zip(m["stats"], other["stats"]):
                    d.add_stat(x, y)
    for a, b in zip(en_tree.get("classes", []), kr_tree.get("classes", [])):
        d.add_name(a.get("name"), b.get("name"))
        for x, y in zip(a.get("ascendancies", []), b.get("ascendancies", [])):
            d.add_name(x.get("name"), y.get("name"))
    add_game_files(d)
    add_filters(d, trade(EN, "filters"), trade(KR, "filters"))
    return d


def add_filters(d: Dictionary, en, kr) -> None:
    """Labels of the trade search form: item classes, rarity, sockets, requirements ... (paired by id).
    Added last, so wording from the game itself wins where both exist."""
    if isinstance(en, dict) and isinstance(kr, dict):
        for key in ("title", "text"):
            if isinstance(en.get(key), str) and isinstance(kr.get(key), str):
                d.add_name(en[key], kr[key])
        for key in ("filters", "options", "option"):
            if key in en and key in kr:
                add_filters(d, en[key], kr[key])
    elif isinstance(en, list) and isinstance(kr, list):
        other = {e.get("id"): e for e in kr if isinstance(e, dict)}
        for e in en:
            if isinstance(e, dict) and e.get("id") in other:
                add_filters(d, e, other[e.get("id")])


def repoe(path: str, korean: bool):
    return json.loads(fetch(f"{REPOE}/{'Korean/' if korean else ''}{path}.min.json"))


def descriptions(node, path=()):
    """Every 'description' / 'display_name' text inside a gem record, with where it sits."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("description", "display_name", "name") and isinstance(value, str):
                yield path + (key,), value
            elif key != "per_level":
                yield from descriptions(value, path + (key,))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from descriptions(value, path + (i,))


def add_game_files(d: Dictionary) -> None:
    """Wording taken from the game's own files (RePoE export): every stat line, including the
    ones skill gems show, plus gem descriptions and tags. Optional: skipped when unreachable."""
    try:
        for name in ["stat_translations"] + ["stat_translations/" + f for f in STAT_FILES]:
            try:
                en, kr = repoe(name, False), repoe(name, True)
            except Exception:
                continue  # a file that only exists for some game versions
            korean = {tuple(x["ids"]): x["Korean"] for x in kr if "Korean" in x}
            for entry in en:
                other = korean.get(tuple(entry["ids"]))
                if not other or len(other) != len(entry["English"]):
                    continue
                for a, b in zip(entry["English"], other):
                    d.add_game_text(a["string"], b["string"], a.get("format") or [])
        en, kr = repoe("gems", False), repoe("gems", True)
        for gem_id, gem in en.items():
            other = dict(descriptions(kr.get(gem_id) or {}))
            for where, text in descriptions(gem):
                ko = other.get(where)
                if ko:
                    (d.add_name if where[-1] != "description" else d.add_text)(text, ko)
        en, kr = repoe("gem_tags", False), repoe("gem_tags", True)
        for tag, text in en.items():
            if text and kr.get(tag):
                d.add_name(text, kr[tag])
    except Exception as ex:
        print(f"Game text files were not available ({ex}); gem descriptions stay in English.")


ITEM_DOMAINS = ("item", "flask", "misc", "abyss_jewel", "affliction_jewel")


def add_affixes(d: Dictionary) -> None:
    """Names of prefixes and suffixes, for magic item names: "Healthy Coral Ring of the Brute"
    is "건강한 산호 반지 - 짐승" in the Korean client. Where one English name has several
    Korean ones, the one most used on ordinary items wins."""
    from collections import Counter, defaultdict
    d.prefix, d.suffix = {}, {}
    try:
        en, kr = repoe("mods", False), repoe("mods", True)
    except Exception as ex:
        print(f"Affix names were not available ({ex}); magic item names stay in English.")
        return
    votes = {"prefix": defaultdict(Counter), "suffix": defaultdict(Counter)}
    for mod_id, mod in en.items():
        kind, name, ko = mod.get("generation_type"), mod.get("name"), (kr.get(mod_id) or {}).get("name")
        if kind in votes and name and ko and name != ko and "FIX ME" not in name and not name.startswith("["):
            if kind == "suffix" and not (name.startswith("of ") and ko.startswith("- ")):
                continue
            votes[kind][name][ko] += 100 if mod.get("domain") in ITEM_DOMAINS else 1
    for kind, out in (("prefix", d.prefix), ("suffix", d.suffix)):
        for name, counts in votes[kind].items():
            out[name] = counts.most_common(1)[0][0]


def write(d: Dictionary) -> Path:
    OUT_DIR.mkdir(exist_ok=True)
    q = lambda s: json.dumps(s, ensure_ascii=False)
    out = OUT_DIR / "ko.lua"
    with out.open("w", encoding="utf-8", newline="\n") as f:
        f.write("-- Generated by gen_korean.py. Do not edit." + "\n" + "local exact, tmpl = {}, {}" + "\n")
        # one small function per block: LuaJIT allows 65536 constants per function
        block = lambda i: ("end)();" + "\n" if i else "") + "(function()" + "\n"
        for i, (k, v) in enumerate(d.exact.items()):
            if i % 2000 == 0:
                f.write(block(i))
            f.write(f"exact[{q(k)}]={q(v)}" + "\n")
        f.write("end)();" + "\n")
        for i, (k, (v, mask, order, fixed)) in enumerate(d.tmpl.items()):
            if i % 2000 == 0:
                f.write(block(i))
            more = f",{q(order)},{q(fixed)}" if fixed else f",{q(order)}" if order else ""
            f.write(f"tmpl[{q(k)}]={{{q(v)},{q(mask)}{more}}}" + "\n")
        f.write("end)();" + "\n" + "local prefix, suffix = {}, {}" + "\n")
        for name, table in (("prefix", getattr(d, "prefix", {})), ("suffix", getattr(d, "suffix", {}))):
            f.write("(function()" + "\n")
            for k, v in table.items():
                f.write(f"{name}[{q(k)}]={q(v)}" + "\n")
            f.write("end)();" + "\n")
        f.write("return { exact = exact, tmpl = tmpl, prefix = prefix, suffix = suffix }" + "\n")
    return out


def main() -> None:
    d = build()
    add_affixes(d)
    out = write(d)
    print(f"{out}: {len(d.exact)} names, {len(d.tmpl)} modifier patterns")


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:  # network problems must not stop PoB from starting
        sys.exit(f"Could not build the Korean dictionary: {ex}")

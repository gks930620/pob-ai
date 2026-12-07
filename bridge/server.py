"""MCP server (stdio) exposing the Path of Building engine to Claude Code.

No third-party dependencies: speaks newline-delimited JSON-RPC directly.
"""
from __future__ import annotations

import json
import os
import re
import sys
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# PoB's Lua code prints to the process stdout, which would corrupt the protocol
# stream. Keep a private copy of stdout for JSON-RPC and point fd 1 at stderr.
_proto = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
os.dup2(2, 1)
sys.stdout = sys.stderr

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pob_engine import GuiEngine, PobEngine, POB_DIR  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "builds"

_headless: PobEngine | None = None


def engine() -> PobEngine:
    """The PoB window if one is open (edits show live), otherwise a hidden engine."""
    gui = GuiEngine.connect()
    if gui:
        return gui
    global _headless
    if _headless is None:
        _headless = PobEngine()
    return _headless


def build_dirs() -> list[Path]:
    """Folders where the PoB GUI saves builds, plus our own output folder."""
    home = Path.home()
    cands = [
        Path(os.environ["POB_BUILDS_DIR"]) if os.environ.get("POB_BUILDS_DIR") else None,
        home / "Documents" / "Path of Building" / "Builds",
        home / "OneDrive" / "Documents" / "Path of Building" / "Builds",
        home / "OneDrive" / "문서" / "Path of Building" / "Builds",
        POB_DIR / "src" / "Builds",  # GUI launched from this source checkout
        OUT_DIR,
    ]
    return [p for p in cands if p and p.is_dir()]


def saved_builds() -> list[Path]:
    files = [f for d in build_dirs() for f in d.rglob("*.xml")]
    return sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)


# Share sites PoB itself supports: page URL pattern -> raw build code URL
SHARE_SITES = [
    (r"pobb\.in/(?:pob/)?([\w-]+)", "https://pobb.in/pob/{}"),
    (r"pastebin\.com/(?:raw/)?(\w+)", "https://pastebin.com/raw/{}"),
    (r"poe\.ninja/(?:poe1/)?pob/(?:raw/)?(\w+)", "https://poe.ninja/poe1/pob/raw/{}"),
    (r"maxroll\.gg/poe/pob/([\w-]+)", "https://maxroll.gg/poe/api/pob/{}"),
    (r"pob\.codes/b/([^?\s/]+)", "https://api.pob.codes/{}/raw"),
    (r"rentry\.co/(\w+)", "https://rentry.co/paste/{}/raw"),
    (r"poedb\.tw/pob/([\w-]+)", "https://poedb.tw/pob/{}/raw"),
]


def http_get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (pob-bridge)"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as ex:
        host = urllib.parse.urlparse(url).netloc
        hint = {403: "access denied (private profile, or the site blocked the request)",
                404: "not found (wrong link or name, or the character no longer exists)",
                429: "rate limited, wait a minute and retry"}.get(ex.code, ex.reason)
        raise RuntimeError(f"{host} answered {ex.code}: {hint}") from None
    except urllib.error.URLError as ex:
        raise RuntimeError(f"Could not reach {urllib.parse.urlparse(url).netloc}: {ex.reason}") from None


def fetch_share_code(url: str) -> str:
    for pattern, raw in SHARE_SITES:
        m = re.search(pattern, url)
        if m:
            return http_get(raw.format(m.group(1))).strip()
    raise RuntimeError("Unsupported link. Supported: pobb.in, pastebin.com, poe.ninja, maxroll.gg, pob.codes, rentry.co, poedb.tw")


def need_build() -> PobEngine:
    e = engine()
    if not e.ready():
        raise RuntimeError("PoB is not showing a build; open one in the window or call load_build." if e.live
                           else "No build loaded. Call load_build first.")
    return e


def overview() -> dict:
    e = engine()
    stats, seen = [], set()
    for s in e.call("stats"):
        if (s["stat"], s["label"]) not in seen:
            seen.add((s["stat"], s["label"]))
            stats.append(s)
    target = "PoB window (changes show live on screen)" if e.live else "hidden engine (no window open)"
    return {"target": target, "info": e.call("info"), "stats": stats}


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------
def t_list_builds(_):
    return [{"path": str(f), "name": f.stem} for f in saved_builds()[:30]] or (
        "No saved builds found. Searched: " + ", ".join(map(str, build_dirs()))
    )


def t_load_build(a):
    e = engine()
    kw = {"discard_unsaved": bool(a.get("discard_unsaved"))}
    if a.get("url"):
        e.load_code(fetch_share_code(a["url"]), a.get("name", "imported"), **kw)
    elif a.get("code"):
        e.load_code(a["code"], a.get("name", "imported"), **kw)
    elif a.get("xml"):
        e.load_xml(a["xml"], a.get("name", "imported"), **kw)
    else:
        path = a.get("path")
        if not path:
            builds = saved_builds()
            if not builds:
                raise RuntimeError("No saved builds found; pass path, code or xml.")
            path = str(builds[0])
        e.load_file(path, **kw)
    return overview()


def t_save_build(a):
    e = need_build()
    name = "".join(c for c in a.get("name", "claude-build") if c not in '\\/:*?"<>|').strip() or "claude-build"
    dirs = [d for d in build_dirs() if d != OUT_DIR]
    target = (dirs[0] if dirs and a.get("to_pob_folder", True) else OUT_DIR)
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"{name}.xml"
    if path.exists() and not a.get("overwrite"):
        raise RuntimeError(f"{path} already exists; pass overwrite=true or another name.")
    path.write_text(e.export_xml(), encoding="utf-8")
    return {"saved": str(path), "code": e.export_code() if a.get("with_code") else None}


def simple(func, *keys, defaults=None):
    def run(a):
        args = [a.get(k, (defaults or {}).get(k)) for k in keys]
        while args and args[-1] is None:
            args.pop()
        return need_build().call(func, *args)
    return run


def t_set_config(a):
    need_build().call("set_config", a["var"], a["value"])
    return overview()


_checkpoints: dict[str, dict] = {}


def t_checkpoint(a):
    e = need_build()
    _checkpoints[a["name"]] = {"xml": e.export_xml(), "stats": e.call("key_stats")}
    return {"saved": a["name"], "checkpoints": list(_checkpoints)}


def t_restore(a):
    if a["name"] not in _checkpoints:
        raise RuntimeError(f"no checkpoint {a['name']}; have {list(_checkpoints)}")
    engine().load_xml(_checkpoints[a["name"]]["xml"], a["name"], discard_unsaved=True)
    return overview()


def t_compare(a):
    e = need_build()
    if a["name"] not in _checkpoints:
        raise RuntimeError(f"no checkpoint {a['name']}; have {list(_checkpoints)}")
    old, new, out = _checkpoints[a["name"]]["stats"], e.call("key_stats"), {}
    for k in sorted(set(old) | set(new)):
        o, n = old.get(k, 0), new.get(k, 0)
        if abs(n - o) > 1e-6:
            out[k] = {"checkpoint": o, "now": n, "pct": round((n - o) / abs(o) * 100, 2) if o else None}
    return out or "no difference in key stats"


def t_list_characters(a):
    q = urllib.parse.urlencode({"accountName": a["account"], "realm": a.get("realm", "pc")})
    chars = json.loads(http_get("https://www.pathofexile.com/character-window/get-characters?" + q))
    if not isinstance(chars, list):
        raise RuntimeError(f"Could not list characters (profile may be private): {chars}")
    return [{"name": c.get("name"), "class": c.get("class"), "level": c.get("level"), "league": c.get("league")} for c in chars]


def t_import_character(a):
    realm = a.get("realm", "pc")
    base = "https://www.pathofexile.com/character-window/"
    chars = json.loads(http_get(base + "get-characters?" + urllib.parse.urlencode({"accountName": a["account"], "realm": realm})))
    if not isinstance(chars, list):
        raise RuntimeError(f"Could not list characters (profile may be private): {chars}")
    char = next((c for c in chars if c.get("name", "").lower() == a["character"].lower()), None)
    if not char:
        raise RuntimeError("Character not found. Available: " + ", ".join(c.get("name", "") for c in chars))
    q = urllib.parse.urlencode({"accountName": a["account"], "character": char["name"], "realm": realm})
    items, passives = http_get(base + "get-items?" + q), http_get(base + "get-passive-skills?" + q)
    if items.strip() == "false" or passives.strip() == "false":
        raise RuntimeError("PoE API refused the character data (characters tab may be private).")
    e = engine()
    e.new(discard_unsaved=bool(a.get("discard_unsaved")))
    e.call("import_character", json.dumps(char), items, passives)
    return overview()


def t_export_code(_):
    return {"code": need_build().export_code()}


def t_new_build(a):
    e = engine()
    e.new(discard_unsaved=bool(a.get("discard_unsaved")))
    return e.call("setup_new_build", a.get("class_name"), a.get("ascendancy"), a.get("level"))


def t_open_window(_):
    if GuiEngine.connect():
        return "The PoB window is already open and connected."
    import importlib.util
    import time
    spec = importlib.util.spec_from_file_location("start_pob", ROOT / "start_pob.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    xml = _headless.export_xml() if _headless and _headless.ready() else None
    mod.start()
    for _ in range(90):
        time.sleep(0.5)
        gui = GuiEngine.connect()
        if gui and gui.ready():
            if xml:  # carry over what was being worked on
                gui.load_xml(xml, "claude-build", discard_unsaved=True)
            return {"opened": True, "carriedOverBuild": bool(xml), "status": gui.status()}
    raise RuntimeError("The PoB window did not come up within 45 seconds.")


def t_window_status(_):
    gui = GuiEngine.connect()
    return {"windowOpen": True, **gui.status()} if gui else {"windowOpen": False, "note": "Using the hidden engine. Call open_pob_window to work in a visible PoB window."}


def t_trade_price(a):
    import trade
    return trade.price(name=a.get("name"), base=a.get("base"), stats=a.get("stats"), realm=a.get("realm"),
                       league=a.get("league"), limit=a.get("limit") or 10, online=a.get("online", True),
                       corrupted=a.get("corrupted"), min_links=a.get("min_links"), details=bool(a.get("details")))


def t_trade_rate(a):
    import trade
    return trade.currency_rate(a.get("want") or "divine", a.get("have") or "chaos", a.get("realm"), a.get("league"))


def t_trade_stats(a):
    import trade
    return trade.find_stats(a["query"], a.get("limit") or 15)


def t_game_status(_):
    """What the game currently is, versus what this copy of PoB knows."""
    import trade
    out = {}
    m = re.search(r'<Version number="([^"]+)"', (ROOT / "pob" / "manifest.xml").read_text(encoding="utf-8"))
    out["pobVersion"] = m.group(1) if m else None
    m = re.search(r'treeVersionList = \{(.*?)\}', (ROOT / "pob" / "src" / "GameVersions.lua").read_text(encoding="utf-8"), re.S)
    trees = re.findall(r'"(\d+_\d+)"', m.group(1)) if m else []
    out["newestPassiveTreeInPob"] = trees[-1].replace("_", ".") if trees else None
    for realm in ("kakao", "global"):
        try:
            out[realm + "Leagues"] = trade.leagues(realm)
        except RuntimeError as ex:
            out[realm + "Leagues"] = str(ex)
    try:
        latest = json.loads(http_get("https://api.github.com/repos/PathOfBuildingCommunity/PathOfBuilding/releases/latest"))
        out["latestPobRelease"] = {"version": latest.get("tag_name"), "published": (latest.get("published_at") or "")[:10]}
        if out["pobVersion"] and latest.get("tag_name", "").lstrip("v") != out["pobVersion"]:
            out["pobIsOutdated"] = "This PoB is older than the latest release, so new league items, gems and balance changes may be missing. Update with: python install.py --update"
    except RuntimeError as ex:
        out["latestPobRelease"] = str(ex)
    out["note"] = "The first league listed is the current challenge league. PoB's numbers are those of pobVersion."
    return out


def t_wiki(a):
    """Item / skill / mechanic page from poedb.tw (data mined from the current game)."""
    import html
    lang = "kr" if (a.get("language") or "en").lower() in ("ko", "kr") else "us"
    page = re.sub(r"['’,]", "", a["title"].strip()).replace(" ", "_")
    url = f"https://poedb.tw/{lang}/{urllib.parse.quote(page)}"
    try:
        raw = http_get(url)
    except RuntimeError as ex:
        if "404" in str(ex):
            return {"error": f"poedb has no page named {a['title']!r}. Use the exact English name of the item, gem, passive or keyword."}
        raise
    m = re.search(r"<main.*?</main>", raw, re.S)
    raw = m.group(0) if m else raw
    raw = re.sub(r"<(script|style|nav|footer|ins)\b.*?</\1>", "", raw, flags=re.S)
    raw = re.sub(r"<br\s*/?>|</(p|div|tr|li|h\d|table)>", "\n", raw)
    raw = re.sub(r"</t[dh]>", " | ", raw)
    text = html.unescape(re.sub(r"<[^>]+>", "", raw))
    text = re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", text)).strip()
    limit = a.get("max_chars") or 6000
    return {"url": url, "text": text[:limit], "truncated": len(text) > limit}


def t_set_language(a):
    gui = GuiEngine.connect()
    if not gui:
        raise RuntimeError("The language switch belongs to the PoB window; open it first (open_pob_window).")
    return {"language": gui.call("set_language", a["language"])}


S, N, B, I = {"type": "string"}, {"type": "number"}, {"type": "boolean"}, {"type": "integer"}
STAT = {"type": "string", "description": "PoB output key, e.g. CombinedDPS, TotalEHP, Life, EnergyShield, Mana, Armour, Evasion"}

TOOLS = {
    "list_builds": (t_list_builds, "List builds saved by the Path of Building GUI (newest first).", {}, []),
    "load_build": (t_load_build,
        "Load a build into the PoB engine and return its summary and sidebar stats. Give one of: url (pobb.in / pastebin / poe.ninja / maxroll / pob.codes / rentry / poedb link), code (PoB share code), path (XML file or text file with a share code), xml. With no argument, loads the build most recently saved in the PoB GUI.",
        {"url": S, "path": S, "code": S, "xml": S, "name": S, "discard_unsaved": B}, []),
    "get_overview": (lambda a: (need_build(), overview())[1], "Class, level, main skill and all sidebar stats (DPS, EHP, life, resists...) of the loaded build.", {}, []),
    "get_skills": (simple("skills"), "Socket groups and gems of the loaded build.", {}, []),
    "get_items": (simple("items"), "Equipped items with full item text.", {}, []),
    "get_tree": (simple("tree"), "Allocated keystones, notables, masteries and point counts.", {}, []),
    "get_config": (simple("config"), "Current Configuration-tab settings (conditions, enemy type, charges...).", {}, []),
    "find_config_options": (simple("config_options", "query"), "Search available Configuration-tab options by variable name or label.", {"query": S}, []),
    "set_config": (t_set_config, "Set a Configuration-tab option and recalculate. Also covers bandit, pantheonMajorGod, pantheonMinorGod and customMods (free-text modifiers, one per line).", {"var": S, "value": {}}, ["var", "value"]),
    "get_output": (simple("output", "keys"), "Raw calculation output values by key.", {"keys": {"type": "array", "items": S}}, ["keys"]),
    "search_output": (simple("output_keys", "pattern"), "Search raw numeric output keys by substring (e.g. 'Resist', 'Leech').", {"pattern": S}, ["pattern"]),
    "set_main_skill_group": (simple("set_main_group", "index"), "Choose which socket group is the main skill.", {"index": I}, ["index"]),
    "find_nodes": (simple("find_nodes", "query"), "Search passive nodes by name or stat text.", {"query": S}, ["query"]),
    "node_impact": (simple("node_impact", "name"), "What-if: stat changes from allocating a passive (including its path) or removing an allocated one. Does not change the build.", {"name": S}, ["name"]),
    "best_nodes": (simple("best_nodes", "stat", "max_points", "limit"), "What-if: rank unallocated notables/keystones within max_points by gain per point for a stat.", {"stat": STAT, "max_points": I, "limit": I}, []),
    "weakest_nodes": (simple("weakest_nodes", "stat", "limit"), "What-if: allocated notables/keystones that contribute least to a stat (candidates to respec).", {"stat": STAT, "limit": I}, []),
    "item_contributions": (simple("item_contributions"), "What-if: DPS/EHP/life lost if each equipped item were removed. Finds weak gear slots.", {}, []),
    "item_impact": (simple("item_impact", "item_text", "slot"), "What-if: stat changes from equipping an item (item text copied from the game or PoB). Does not change the build.", {"item_text": S, "slot": S}, ["item_text"]),
    "alloc_node": (simple("alloc_node", "name"), "Edit: allocate a passive node and the path to it.", {"name": S}, ["name"]),
    "dealloc_node": (simple("dealloc_node", "name"), "Edit: deallocate a passive node (and nodes depending on it).", {"name": S}, ["name"]),
    "undo_tree": (simple("undo_tree"), "Edit: undo the last passive tree change.", {}, []),
    "equip_item": (simple("equip_item", "item_text", "slot"), "Edit: add an item and equip it. To modify an equipped item (anoint, quality, unique variant via 'Selected Variant: N', crafted mods), take its text from get_items, change it and equip it again. Jewels go in slot 'Jewel <nodeId>'.", {"item_text": S, "slot": S}, ["item_text"]),
    "set_gem": (simple("set_gem", "group", "gem", "fields"), "Edit: change level/quality/enabled of a gem (1-based group and gem index).", {"group": I, "gem": I, "fields": {"type": "object"}}, ["group", "gem", "fields"]),
    "set_level": (simple("set_level", "level"), "Edit: set character level.", {"level": I}, ["level"]),
    "save_build": (t_save_build, "Save the loaded build as XML so it can be opened in the PoB GUI. Saves into PoB's Builds folder when found, otherwise ./builds.", {"name": S, "overwrite": B, "to_pob_folder": B, "with_code": B}, ["name"]),
    # --- skills / gems ---
    "find_gems": (simple("find_gems", "query", "kind"), "Search skill gems by name or tag. kind: 'support' or 'active'.", {"query": S, "kind": S}, []),
    "add_skill_group": (simple("add_group", "group"), "Edit: add a socket group. group = {label?, slot?, main?, gems:[{name, level?, quality?}]}.", {"group": {"type": "object"}}, ["group"]),
    "remove_skill_group": (simple("remove_group", "index"), "Edit: delete a socket group.", {"index": I}, ["index"]),
    "set_skill_group": (simple("set_group", "index", "fields"), "Edit: change a socket group: enabled, label, slot, includeInFullDPS, mainActiveSkill.", {"index": I, "fields": {"type": "object"}}, ["index", "fields"]),
    "add_gem": (simple("add_gem", "group", "name", "level", "quality"), "Edit: add a gem to a socket group.", {"group": I, "name": S, "level": I, "quality": I}, ["group", "name"]),
    "replace_gem": (simple("replace_gem", "group", "gem", "name", "level", "quality"), "Edit: replace a gem in a socket group with another gem.", {"group": I, "gem": I, "name": S, "level": I, "quality": I}, ["group", "gem", "name"]),
    "remove_gem": (simple("remove_gem", "group", "gem"), "Edit: remove a gem from a socket group.", {"group": I, "gem": I}, ["group", "gem"]),
    "main_skill_options": (simple("main_skill_options"), "Active skills in the main socket group and their selectable parts/stages/minions.", {}, []),
    "set_main_skill": (simple("set_main_skill", "options"), "Edit: choose main skill. options = {group?, activeSkill?, skillPart?, stageCount?, mineCount?, minion?}.", {"options": {"type": "object"}}, ["options"]),
    "best_supports": (simple("best_supports", "options"), "What-if: try every support gem in a group and rank by a stat. options = {group?, replace? (gem index to replace instead of adding), stat?, limit?, includeAwakened?}. Takes 10-60s.", {"options": {"type": "object"}}, []),
    # --- passive tree ---
    "alloc_nodes": (simple("alloc_nodes", "names"), "Edit: allocate several passives in order (names or node ids), each with its path.", {"names": {"type": "array"}}, ["names"]),
    "dealloc_node_id": (simple("dealloc_node_id", "node_id"), "Edit: deallocate a passive by node id (use for masteries/duplicated names).", {"node_id": I}, ["node_id"]),
    "list_masteries": (simple("list_masteries", "query", "only_reachable"), "Mastery nodes with their selectable effects (effectId + stats).", {"query": S, "only_reachable": B}, []),
    "set_mastery": (simple("set_mastery", "node_id", "effect_id"), "Edit: allocate a mastery node with the chosen effect, or change its effect.", {"node_id": I, "effect_id": I}, ["node_id", "effect_id"]),
    "list_classes": (simple("list_classes"), "All classes and their ascendancies.", {}, []),
    "set_class": (simple("set_class", "class_name", "ascendancy"), "Edit: change class and/or ascendancy. Resets the tree if the new class start is not connected.", {"class_name": S, "ascendancy": S}, []),
    "reset_tree": (simple("reset_tree"), "Edit: deallocate all passives.", {}, []),
    "import_tree_url": (simple("import_tree_url", "url"), "Edit: replace the passive tree from an official passive-skill-tree URL.", {"url": S}, ["url"]),
    "export_tree_url": (simple("export_tree_url"), "Passive tree as an official tree URL.", {}, []),
    "list_tree_specs": (simple("list_specs"), "Passive tree specs stored in the build.", {}, []),
    "set_active_tree_spec": (simple("set_active_spec", "index"), "Edit: switch the active passive tree spec.", {"index": I}, ["index"]),
    # --- items ---
    "list_slots": (simple("list_slots"), "All equipment, flask and jewel socket slots with what is in them. Jewel slots are named 'Jewel <nodeId>'.", {}, []),
    "unequip": (simple("unequip", "slot"), "Edit: empty an item/jewel/flask slot.", {"slot": S}, ["slot"]),
    "set_flask_active": (simple("set_flask_active", "slot", "active"), "Edit: toggle a flask on or off.", {"slot": S, "active": B}, ["slot", "active"]),
    "find_uniques": (simple("find_uniques", "query", "limit"), "Search PoB's unique item database by name or mod text. Returns item text usable with item_impact/equip_item.", {"query": S, "limit": I}, ["query"]),
    "find_item_bases": (simple("find_bases", "query", "item_type"), "Search base item types (for writing rare item text).", {"query": S, "item_type": S}, []),
    # --- item knowledge, game version, prices ---
    "find_item_mods": (simple("find_mods", "query", "item_tag", "limit"), "Search the modifiers that can roll on items (prefixes/suffixes with tier names, required item level, and which item kinds they roll on). item_tag narrows to one kind, e.g. ring, amulet, belt, helmet, body_armour, gloves, boots, bow, wand, shield.", {"query": S, "item_tag": S, "limit": I}, ["query"]),
    "check_build_validity": (simple("check_validity"), "Check the loaded build against the current game data: outdated passive tree, uniques that are unobtainable or use legacy stats, legacy/removed gems, league-specific drops. Run this before recommending or finishing a build, together with game_status.", {}, []),
    "game_status": (t_game_status, "Current leagues (Korean and international servers), this PoB's version and newest passive tree, and whether a newer PoB release exists. Use it to make sure advice fits the league being played.", {}, []),
    "wiki_lookup": (t_wiki, "Read the poedb.tw page of an item, gem, passive, keyword or mechanic: exact stats, drop sources, related items, release version. title is the exact English name, e.g. Kaom's Heart, Spell Suppression. language 'ko' returns the Korean page with the official Korean names.", {"title": S, "language": S, "max_chars": I}, ["title"]),
    "trade_price": (t_trade_price, "Asking prices on the official trade site. realm 'kakao' = Korean server (default), 'global' = international. Give name (exact English unique/gem/currency item name) and/or base (base type) and/or stats: a list of {stat, min, max} where stat is modifier text like '+# to maximum Life' or a filter id from find_trade_stats. League defaults to the current challenge league. Paced: a few seconds per call, so ask only for what matters.", {"name": S, "base": S, "stats": {"type": "array", "items": {"type": "object"}}, "realm": S, "league": S, "limit": I, "online": B, "corrupted": B, "min_links": I, "details": B}, []),
    "trade_currency_rate": (t_trade_rate, "Exchange rate between two currencies on the trade site, e.g. want='divine', have='chaos' (ids: chaos, divine, exalted, mirror, alch, vaal...).", {"want": S, "have": S, "realm": S, "league": S}, []),
    "find_trade_stats": (t_trade_stats, "Look up trade filter ids for a modifier (pseudo totals such as 'total elemental resistance' are listed first). Use the id in trade_price stats.", {"query": S, "limit": I}, ["query"]),
    "set_language": (t_set_language, "Switch the PoB window between Korean ('ko') and English ('en'). Same as the language button in the window.", {"language": S}, ["language"]),
    # --- build ---
    "new_build": (t_new_build, "Start an empty build. Replaces the loaded build.", {"class_name": S, "ascendancy": S, "level": I, "discard_unsaved": B}, []),
    "open_pob_window": (t_open_window, "Open the real Path of Building window with the live link. From then on every tool reads and edits the build shown on screen, and the user can edit it too. Carries over the build currently loaded in the hidden engine.", {}, []),
    "pob_window_status": (t_window_status, "Whether a live PoB window is connected, which build it shows and whether it has unsaved changes. When a window is open, load/new refuse to replace unsaved work unless discard_unsaved=true.", {}, []),
    "checkpoint": (t_checkpoint, "Remember the current build state under a name, to compare or restore later.", {"name": S}, ["name"]),
    "restore_checkpoint": (t_restore, "Edit: go back to a remembered build state.", {"name": S}, ["name"]),
    "compare_to_checkpoint": (t_compare, "Key stat differences between a checkpoint and the current build.", {"name": S}, ["name"]),
    "run_lua": (simple("run_lua", "code"), "Escape hatch: run Lua inside the PoB engine for anything the other tools do not cover. Globals: build, main, data, bridge. Use 'return ...' to get a value. Set build.buildFlag=true and call runCallback('OnFrame') after edits.", {"code": S}, ["code"]),
    # --- remaining GUI features ---
    "export_code": (t_export_code, "PoB share code of the loaded build (paste into PoB: Import/Export Build > Import from code).", {}, []),
    "list_characters": (t_list_characters, "List an account's PoE1 characters from the official site (profile and characters tab must be public). account looks like Name#1234.", {"account": S, "realm": S}, ["account"]),
    "import_character": (t_import_character, "Import a live character (items, gems, passive tree) from the official site into a fresh build. Config options are not imported.", {"account": S, "character": S, "realm": S, "discard_unsaved": B}, ["account", "character"]),
    "new_tree_spec": (simple("new_spec", "title", "copy_from"), "Edit: add a passive tree spec (empty, or a copy of spec index copy_from) and switch to it.", {"title": S, "copy_from": I}, []),
    "rename_tree_spec": (simple("rename_spec", "index", "title"), "Edit: rename a passive tree spec.", {"index": I, "title": S}, ["index", "title"]),
    "delete_tree_spec": (simple("delete_spec", "index"), "Edit: delete a passive tree spec.", {"index": I}, ["index"]),
    "convert_tree_to_latest": (simple("convert_tree"), "Edit: convert the active passive tree to the newest tree version. Some nodes may be dropped.", {}, []),
    "list_item_sets": (simple("list_item_sets"), "Item sets stored in the build.", {}, []),
    "set_item_set": (simple("set_item_set", "options"), "Edit: item sets. options = {id} to switch (+title to rename), {new: 'name', copyFrom?: id} to create, {delete: id}.", {"options": {"type": "object"}}, ["options"]),
    "list_skill_sets": (simple("list_skill_sets"), "Skill sets stored in the build.", {}, []),
    "set_skill_set": (simple("set_skill_set", "options"), "Edit: skill sets. options = {id} to switch (+title to rename), {new: 'name', copyFrom?: id} to create, {delete: id}.", {"options": {"type": "object"}}, ["options"]),
    "get_notes": (simple("get_notes"), "Text of the build's Notes tab.", {}, []),
    "set_notes": (simple("set_notes", "text"), "Edit: replace the Notes tab text.", {"text": S}, ["text"]),
    "get_breakdown": (simple("breakdown", "stat"), "How PoB arrived at a number (Calcs tab breakdown). Call without stat to list available keys.", {"stat": S}, []),
    "get_minion_stats": (simple("minion_stats"), "Calculated stats of the main skill's minion.", {}, []),
    "find_rare_templates": (simple("find_rare_templates", "query"), "Search PoB's rare item templates by name, base or type.", {"query": S}, []),
}


def handle(msg: dict):
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        return {"protocolVersion": msg["params"].get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "pob", "version": "0.1.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": n, "description": d,
                           "inputSchema": {"type": "object", "properties": p, "required": r}}
                          for n, (_, d, p, r) in TOOLS.items()]}
    if method == "tools/call":
        name, args = msg["params"]["name"], msg["params"].get("arguments") or {}
        try:
            if name not in TOOLS:
                raise RuntimeError(f"unknown tool {name}")
            result = TOOLS[name][0](args)
            text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
            return {"content": [{"type": "text", "text": text}]}
        except Exception as ex:  # report to the model instead of crashing the server
            traceback.print_exc()
            return {"content": [{"type": "text", "text": f"Error: {ex}"}], "isError": True}
    if mid is None:
        return None  # notification
    raise LookupError(method)


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        try:
            result = handle(msg)
            if msg.get("id") is None:
                continue
            reply = {"jsonrpc": "2.0", "id": msg["id"], "result": result}
        except LookupError:
            reply = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32601, "message": "Method not found"}}
        _proto.write(json.dumps(reply, ensure_ascii=False) + "\n")
        _proto.flush()


if __name__ == "__main__":
    main()

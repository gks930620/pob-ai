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
from pob_engine import PobEngine, POB_DIR  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "builds"

_engine: PobEngine | None = None
_loaded = False


def engine() -> PobEngine:
    global _engine
    if _engine is None:
        _engine = PobEngine()
    return _engine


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
    if not _loaded:
        raise RuntimeError("No build loaded. Call load_build first.")
    return engine()


def overview() -> dict:
    e = engine()
    stats, seen = [], set()
    for s in e.call("stats"):
        if (s["stat"], s["label"]) not in seen:
            seen.add((s["stat"], s["label"]))
            stats.append(s)
    return {"info": e.call("info"), "stats": stats}


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------
def t_list_builds(_):
    return [{"path": str(f), "name": f.stem} for f in saved_builds()[:30]] or (
        "No saved builds found. Searched: " + ", ".join(map(str, build_dirs()))
    )


def t_load_build(a):
    global _loaded
    e = engine()
    if a.get("url"):
        e.load_code(fetch_share_code(a["url"]), a.get("name", "imported"))
    elif a.get("code"):
        e.load_code(a["code"], a.get("name", "imported"))
    elif a.get("xml"):
        e.load_xml(a["xml"], a.get("name", "imported"))
    else:
        path = a.get("path")
        if not path:
            builds = saved_builds()
            if not builds:
                raise RuntimeError("No saved builds found; pass path, code or xml.")
            path = str(builds[0])
        e.load_file(path)
    _loaded = True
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
    engine().load_xml(_checkpoints[a["name"]]["xml"], a["name"])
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
    global _loaded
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
    engine().call("import_character", json.dumps(char), items, passives)
    _loaded = True
    return overview()


def t_export_code(_):
    return {"code": need_build().export_code()}


def t_new_build(a):
    global _loaded
    r = engine().call("new_build", a.get("class_name"), a.get("ascendancy"), a.get("level"))
    _loaded = True
    return r


S, N, B, I = {"type": "string"}, {"type": "number"}, {"type": "boolean"}, {"type": "integer"}
STAT = {"type": "string", "description": "PoB output key, e.g. CombinedDPS, TotalEHP, Life, EnergyShield, Mana, Armour, Evasion"}

TOOLS = {
    "list_builds": (t_list_builds, "List builds saved by the Path of Building GUI (newest first).", {}, []),
    "load_build": (t_load_build,
        "Load a build into the PoB engine and return its summary and sidebar stats. Give one of: url (pobb.in / pastebin / poe.ninja / maxroll / pob.codes / rentry / poedb link), code (PoB share code), path (XML file or text file with a share code), xml. With no argument, loads the build most recently saved in the PoB GUI.",
        {"url": S, "path": S, "code": S, "xml": S, "name": S}, []),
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
    # --- build ---
    "new_build": (t_new_build, "Start an empty build. Replaces the loaded build.", {"class_name": S, "ascendancy": S, "level": I}, []),
    "checkpoint": (t_checkpoint, "Remember the current build state under a name, to compare or restore later.", {"name": S}, ["name"]),
    "restore_checkpoint": (t_restore, "Edit: go back to a remembered build state.", {"name": S}, ["name"]),
    "compare_to_checkpoint": (t_compare, "Key stat differences between a checkpoint and the current build.", {"name": S}, ["name"]),
    "run_lua": (simple("run_lua", "code"), "Escape hatch: run Lua inside the PoB engine for anything the other tools do not cover. Globals: build, main, data, bridge. Use 'return ...' to get a value. Set build.buildFlag=true and call runCallback('OnFrame') after edits.", {"code": S}, ["code"]),
    # --- remaining GUI features ---
    "export_code": (t_export_code, "PoB share code of the loaded build (paste into PoB: Import/Export Build > Import from code).", {}, []),
    "list_characters": (t_list_characters, "List an account's PoE1 characters from the official site (profile and characters tab must be public). account looks like Name#1234.", {"account": S, "realm": S}, ["account"]),
    "import_character": (t_import_character, "Import a live character (items, gems, passive tree) from the official site into a fresh build. Config options are not imported.", {"account": S, "character": S, "realm": S}, ["account", "character"]),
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

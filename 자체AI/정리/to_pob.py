"""Turn collected characters into Path of Building builds and a table of facts about them.

    python 자체AI/정리/to_pob.py [--league Covens] [--limit 100000]

For every file in data/<league>/raw/ this loads the character into the real PoB calculator
(the same import PoB's own "Import from website" does) and writes

    data/<league>/pob/<rank>.xml        the build, opens in Path of Building
    data/<league>/summary.jsonl         one line per build: class, main skill, stats, gems,
                                        items, keystones, notables, allocated passive ids

Already converted characters are skipped, so it can run again while collection goes on.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
sys.path.insert(0, str(HERE.parent.parent / "bridge"))
from pob_engine import PobEngine  # noqa: E402

# what the sidebar shows; kept small on purpose, the XML has everything
STATS = ["CombinedDPS", "TotalDPS", "FullDPS", "Life", "EnergyShield", "Mana", "TotalEHP", "Armour", "Evasion",
         "FireResist", "ColdResist", "LightningResist", "ChaosResist", "BlockChance", "SpellSuppressionChance"]


def main(league: str, limit: int) -> None:
    folder = DATA / league
    out = folder / "pob"
    out.mkdir(parents=True, exist_ok=True)
    engine, done, failed = PobEngine(), 0, 0
    with (folder / "summary.jsonl").open("a", encoding="utf-8") as table:
        for raw in sorted((folder / "raw").glob("*.json")):
            target = out / (raw.stem + ".xml")
            if target.exists() or done >= limit:
                continue
            d = json.loads(raw.read_text(encoding="utf-8"))
            char = d["items"].get("character") or d["ladder"]["character"]
            try:
                engine.new()
                info = engine.call("import_character", json.dumps(char), json.dumps(d["items"]), json.dumps(d["passives"]))
                stats = {s["stat"]: s["value"] for s in engine.call("stats") if s.get("stat") in STATS}
                skills = [{"main": g.get("main", False), "slot": g.get("slot"), "enabled": g.get("enabled", True),
                           "gems": [{"name": x["name"], "support": x.get("support", False), "level": x.get("level"),
                                     "quality": x.get("quality")} for x in g.get("gems", [])]}
                          for g in engine.call("skills")]
                items = [{"slot": i.get("slot"), "name": i.get("name"), "base": i.get("base"), "rarity": i.get("rarity")}
                         for i in engine.call("items")]
                tree = engine.call("tree")
                target.write_text(engine.export_xml(), encoding="utf-8")
            except Exception as ex:  # one odd character must not stop the rest
                failed += 1
                print(f"  rank {raw.stem}: {str(ex)[:120]}")
                continue
            row = {"rank": d["ladder"]["rank"], "level": char.get("level"), "class": char.get("class"),
                   "dead": d["ladder"].get("dead", False), "info": info, "stats": stats,
                   "skills": skills, "items": items, "tree": tree, "nodes": d["passives"].get("hashes", [])}
            table.write(json.dumps(row, ensure_ascii=False) + "\n")
            done += 1
            if done % 20 == 0:
                print(f"  converted {done}", flush=True)
    print(f"{out}: {done} new builds, {failed} failed")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--league", default="Covens")
    p.add_argument("--limit", type=int, default=100000)
    a = p.parse_args()
    main(a.league, a.limit)

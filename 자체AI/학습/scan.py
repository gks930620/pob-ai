"""Make the material the model learns from.

    python 자체AI/학습/scan.py [--league Covens] [--variants 6] [--limit 100000]

For each collected build this asks Path of Building: "if this one node were added, or this one
group of points removed, how would damage and toughness change?" for every possible change.
It asks the same for several unfinished versions of the build (some points taken out at random),
so the model also sees builds that are not finished yet.

Writes data/<league>/학습/scan.jsonl, one line per build state. Builds already done are skipped.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
sys.path.insert(0, str(HERE.parent.parent / "bridge"))
from pob_engine import PobEngine  # noqa: E402


def drop_outdated(folder: Path, target: Path, skipped: Path) -> None:
    """Throw away material whose build is now understood differently (another main skill, other damage),
    so a fix in the engine or in search.lua only costs the builds it touches. Compares with summary.jsonl."""
    now = {}
    for line in (folder / "summary.jsonl").open(encoding="utf-8"):
        r = json.loads(line)
        now[f'{r["rank"]:05d}'] = r["info"]
    good, first = [], {}
    rows = [json.loads(line) for line in target.open(encoding="utf-8") if line.strip()]
    for r in rows:
        if r["variant"] == 0:
            i = now.get(r["rank"], {})
            first[r["rank"]] = bool(i.get("real")) and i.get("mainSkill") == r["skill"] \
                and abs(i["mainDps"] - r["dps"]) <= 0.01 * r["dps"]
    good = [r for r in rows if first.get(r["rank"])]
    if len(good) < len(rows):
        tmp = target.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in good), encoding="utf-8")
        tmp.replace(target)
    skipped.unlink(missing_ok=True)
    print(f"kept {sum(first.values())} of {len(first)} scanned builds", flush=True)


def main(league: str, variants: int, limit: int) -> None:
    folder = DATA / league
    out = folder / "학습"
    out.mkdir(parents=True, exist_ok=True)
    target = out / "scan.jsonl"
    seen = set()
    if target.exists():
        drop_outdated(folder, target, out / "skipped.txt")
        seen = {json.loads(line)["rank"] for line in target.open(encoding="utf-8") if line.strip()}
    skipped = out / "skipped.txt"
    if skipped.exists():
        seen |= set(skipped.read_text(encoding="utf-8").split())
    engine = PobEngine()
    engine.run((HERE.parent / "탐색" / "search.lua").read_text(encoding="utf-8"), name="search.lua")
    done, began = 0, time.time()
    with target.open("a", encoding="utf-8") as table, skipped.open("a", encoding="utf-8") as skip:
        for f in sorted((folder / "pob").glob("*.xml")):
            if f.stem in seen or done >= limit:
                continue
            xml = f.read_text(encoding="utf-8")
            try:
                for v in range(variants):
                    engine.load_xml(xml, f.stem)
                    if v == 0:
                        engine.run("search.fight_settings()")
                        main_skill = json.loads(engine.run("return search.pick_main()"))
                        # finding the main skill is slow: keep the answer for the other variants
                        xml = engine.export_xml()
                        state = json.loads(engine.run("return search.state()"))
                        if not main_skill["real"] or state["ehp"] <= 0:
                            skip.write(f.stem + "\n")
                            skip.flush()
                            break
                        if not (out / "nodes.json").exists():
                            (out / "nodes.json").write_text(engine.run("return search.node_table()"), encoding="utf-8")
                    else:
                        # variants 1.. take out more and more points: 6, 12, 18 ...
                        engine.run(f"return search.perturb({6 * v}, {int(f.stem) * 100 + v})")
                    row = json.loads(engine.run("return search.scan(6)"))
                    row.update(rank=f.stem, variant=v)
                    table.write(json.dumps(row, ensure_ascii=False) + "\n")
                else:
                    done += 1
                    table.flush()
                    if done % 5 == 0:
                        print(f"  {done} builds, {time.time() - began:.0f}s", flush=True)
            except Exception as ex:  # one odd build must not stop the rest
                print(f"  {f.stem}: {str(ex)[:150]}", flush=True)
    print(f"{target}: {done} new builds in {time.time() - began:.0f}s")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--league", default="Covens")
    p.add_argument("--variants", type=int, default=6)
    p.add_argument("--limit", type=int, default=100000)
    a = p.parse_args()
    main(a.league, a.variants, a.limit)

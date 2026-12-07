"""Let the program try passive tree changes on a collected build and keep the ones PoB scores higher.

    python 자체AI/탐색/improve_tree.py --rank 12                one build
    python 자체AI/탐색/improve_tree.py --limit 5                 the first five usable builds
    options: --goal balance|dps|tank   --rounds 15   --league Covens

Each round takes out the points that matter least, spends them again on whatever raises the
score most, and keeps the result only when the score rose. The score is damage x toughness as
calculated by Path of Building. Gear, gems and the number of points stay as they were.

Writes data/<league>/탐색/<rank>.xml (opens in Path of Building) and adds every accepted change
to data/<league>/탐색/log.jsonl. That log is what the learning step will later learn from.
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

GOALS = {"balance": (1.0, 1.0), "dps": (1.0, 0.3), "tank": (0.3, 1.0)}


def improve(engine: PobEngine, xml: Path, goal: str, rounds: int, log, rank: str) -> dict | None:
    engine.load_xml(xml.read_text(encoding="utf-8"), xml.stem)
    # a freshly imported character has no charges switched on, which makes charge nodes look worthless
    for key in ("usePowerCharges", "useFrenzyCharges", "useEnduranceCharges"):
        engine.call("set_config", key, True)
    main = json.loads(engine.run("return search.pick_main()"))
    start = json.loads(engine.run("return search.state()"))
    worn = [i for i in engine.call("items") if "Swap" not in i["slot"] and "Flask" not in i["slot"]]
    if start["dps"] <= 0 or start["ehp"] <= 0 or main["skill"] in (None, "Default Attack") or len(worn) < 8:
        print(f"{rank}: 장비를 벗겨 두었거나 계산할 스킬이 없어 건너뜀")
        return None
    w = GOALS[goal]
    print(f"\n[{rank}] {main['skill']}  딜 {start['dps']:,.0f} / 생존력 {start['ehp']:,.0f} / 포인트 {start['points']}")
    for n in range(1, rounds + 1):
        r = json.loads(engine.run(f"return search.round({w[0]}, {w[1]}, 5, 6)"))
        if not r.get("improved"):
            print(f"  {n}번째: 더 나은 바꿈을 찾지 못해 멈춤")
            break
        print(f"  {n}번째: {', '.join(r['removed']) or '일반 노드'} ({r['points']}포인트) 빼고 → "
              f"{', '.join(r['added'])}  점수 +{r['gainPct']:.1f}%")
        log.write(json.dumps({"rank": rank, "skill": main["skill"], "goal": goal, "round": n, **r}, ensure_ascii=False) + "\n")
    end = json.loads(engine.run("return search.state()"))
    print(f"  결과: 딜 {start['dps']:,.0f} → {end['dps']:,.0f} ({100 * (end['dps'] / start['dps'] - 1):+.1f}%), "
          f"생존력 {start['ehp']:,.0f} → {end['ehp']:,.0f} ({100 * (end['ehp'] / start['ehp'] - 1):+.1f}%), "
          f"포인트 {start['points']} → {end['points']}")
    return {"rank": rank, "skill": main["skill"], "start": start, "end": end}


def main(league: str, rank: int | None, limit: int, goal: str, rounds: int) -> None:
    folder = DATA / league
    out = folder / "탐색"
    out.mkdir(parents=True, exist_ok=True)
    files = sorted((folder / "pob").glob("*.xml"))
    if rank is not None:
        files = [f for f in files if int(f.stem) == rank]
    engine = PobEngine()
    engine.run((HERE / "search.lua").read_text(encoding="utf-8"), name="search.lua")
    done, began = 0, time.time()
    with (out / "log.jsonl").open("a", encoding="utf-8") as log:
        for f in files:
            if done >= limit:
                break
            try:
                res = improve(engine, f, goal, rounds, log, f.stem)
            except Exception as ex:  # one odd build must not stop the rest
                print(f"{f.stem}: {str(ex)[:150]}")
                continue
            if res:
                (out / f.name).write_text(engine.export_xml(), encoding="utf-8")
                done += 1
            log.flush()
    print(f"\n{done}개 빌드, {time.time() - began:.0f}초. 결과: {out}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--league", default="Covens")
    p.add_argument("--rank", type=int)
    p.add_argument("--limit", type=int, default=1)
    p.add_argument("--goal", choices=list(GOALS), default="balance")
    p.add_argument("--rounds", type=int, default=15)
    a = p.parse_args()
    main(a.league, a.rank, a.limit, a.goal, a.rounds)

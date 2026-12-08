"""Let the program try passive tree changes on a collected build and keep the ones PoB scores higher.

    python 자체AI/탐색/improve_tree.py --rank 12                one build
    python 자체AI/탐색/improve_tree.py --limit 5                 the first five usable builds
    python 자체AI/탐색/improve_tree.py --limit 5 --model         let the trained model advise
    python 자체AI/탐색/improve_tree.py --limit 5 --model --gems  also swap support gems of the main skill
    options: --goal balance|dps|tank   --rounds 15   --league Covens   --held-out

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
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
sys.path.insert(0, str(HERE.parent.parent / "bridge"))
from pob_engine import PobEngine  # noqa: E402

GOALS = {"balance": (1.0, 1.0), "dps": (1.0, 0.3), "tank": (0.3, 1.0)}


def held_out(rank: str) -> bool:
    """The builds the model was never trained on (same rule as 학습/train.py)."""
    return zlib.crc32(rank.encode()) % 5 == 0


def gem_taste(league: str) -> dict[str, dict[str, float]]:
    """For each main skill: the share of its players who link each support gem to it (plain counting)."""
    path = DATA / league / "summary.jsonl"
    users: dict[str, int] = {}
    count: dict[str, dict[str, int]] = {}
    for line in path.open(encoding="utf-8"):
        r = json.loads(line)
        skill = (r.get("info") or {}).get("mainSkill")
        for g in r.get("skills") or []:
            names = {x["name"] for x in g["gems"]}
            if skill and any(x["name"] == skill or skill.startswith(x["name"]) for x in g["gems"] if not x.get("support")):
                users[skill] = users.get(skill, 0) + 1
                c = count.setdefault(skill, {})
                for x in g["gems"]:
                    if x.get("support"):
                        c[x["name"]] = c.get(x["name"], 0) + 1
                break
    return {k: {g: n / users[k] - 0.5 for g, n in c.items()} for k, c in count.items() if users[k] >= 3}


def improve(engine: PobEngine, xml: Path, goal: str, rounds: int, log, rank: str, advisor=None,
            gems: dict | None = None) -> dict | None:
    engine.load_xml(xml.read_text(encoding="utf-8"), xml.stem)
    # a freshly imported character has no charges switched on, which makes charge nodes look worthless
    for key in ("usePowerCharges", "useFrenzyCharges", "useEnduranceCharges"):
        engine.call("set_config", key, True)
    # in a real fight Trinity / Unholy Trinity keep their resonance near the cap; PoB starts at 0
    for key in ("configResonanceCount", "configUnholyResonanceCount"):
        engine.call("set_config", key, 50)
    main = json.loads(engine.run("return search.pick_main()"))
    start = json.loads(engine.run("return search.state()"))
    worn = [i for i in engine.call("items") if "Swap" not in i["slot"] and "Flask" not in i["slot"]]
    if start["dps"] <= 0 or start["ehp"] <= 0 or main["skill"] in (None, "Default Attack") or len(worn) < 8:
        print(f"{rank}: 장비를 벗겨 두었거나 계산할 스킬이 없어 건너뜀")
        return None
    w = GOALS[goal]
    engine.run("search.advise(nil, nil) search.take_calcs()")
    print(f"\n[{rank}] {main['skill']}  딜 {start['dps']:,.0f} / 생존력 {start['ehp']:,.0f} / 포인트 {start['points']}")
    for n in range(1, rounds + 1):
        if advisor:
            advisor.advise(engine)
        r = json.loads(engine.run(f"return search.round({w[0]}, {w[1]}, 5, 6)"))
        if not r.get("improved"):
            print(f"  {n}번째: 더 나은 바꿈을 찾지 못해 멈춤")
            break
        print(f"  {n}번째: {', '.join(r['removed']) or '일반 노드'} ({r['points']}포인트) 빼고 → "
              f"{', '.join(r['added'])}  점수 +{r['gainPct']:.1f}%"
              + (f" (PoB {r['pobPct']:+.1f}%, 선호도 {r['tasteChange']:+.2f})" if "pobPct" in r else ""))
        log.write(json.dumps({"rank": rank, "skill": main["skill"], "goal": goal, "round": n, **r}, ensure_ascii=False) + "\n")
    if gems is not None:
        taste = gems.get(main["skill"])
        arg = json.dumps(json.dumps(taste)) if taste else "nil"
        engine.run("search.gemTaste = nil")
        if not taste:
            print("  젬: 이 스킬을 쓰는 상위 유저가 3명 미만이라 젬은 건드리지 않음")
        for n in range(1, 5 if taste else 1):
            r = json.loads(engine.run(f"return search.gem_round({w[0]}, {w[1]}, {arg}, 10)"))
            arg = "nil"
            if not r.get("improved"):
                print(f"  젬 {n}번째: 더 나은 보조 젬을 찾지 못해 멈춤")
                break
            print(f"  젬 {n}번째: {r['removed'][0]} → {r['added'][0]}  점수 +{r['gainPct']:.1f}% (PoB {r['pobPct']:+.1f}%)")
            log.write(json.dumps({"rank": rank, "skill": main["skill"], "goal": goal, "gem": n, **r}, ensure_ascii=False) + "\n")
    end = json.loads(engine.run("return search.state()"))
    calcs = int(engine.run("return search.take_calcs()"))
    print(f"  결과: 딜 {start['dps']:,.0f} → {end['dps']:,.0f} ({100 * (end['dps'] / start['dps'] - 1):+.1f}%), "
          f"생존력 {start['ehp']:,.0f} → {end['ehp']:,.0f} ({100 * (end['ehp'] / start['ehp'] - 1):+.1f}%), "
          f"포인트 {start['points']} → {end['points']}, PoB 계산 {calcs:,}번")
    return {"rank": rank, "skill": main["skill"], "start": start, "end": end, "calcs": calcs}


def main(league: str, rank: int | None, limit: int, goal: str, rounds: int, model: bool, only_held_out: bool,
         gems: bool = False) -> None:
    folder = DATA / league
    out = folder / ("탐색_모델" if model else "탐색")
    out.mkdir(parents=True, exist_ok=True)
    files = sorted((folder / "pob").glob("*.xml"))
    if rank is not None:
        files = [f for f in files if int(f.stem) == rank]
    if only_held_out:
        files = [f for f in files if held_out(f.stem)]
    advisor = None
    if model:
        sys.path.insert(0, str(HERE.parent / "학습"))
        from advisor import Advisor
        advisor = Advisor(folder / "학습" / "model.pt")
    results = []
    taste_by_skill = gem_taste(league) if gems else None
    engine = PobEngine()
    engine.run((HERE / "search.lua").read_text(encoding="utf-8"), name="search.lua")
    done, began = 0, time.time()
    with (out / "log.jsonl").open("a", encoding="utf-8") as log:
        for f in files:
            if done >= limit:
                break
            try:
                res = improve(engine, f, goal, rounds, log, f.stem, advisor, taste_by_skill)
            except Exception as ex:  # one odd build must not stop the rest
                print(f"{f.stem}: {str(ex)[:150]}")
                continue
            if res:
                (out / f.name).write_text(engine.export_xml(), encoding="utf-8")
                done += 1
                results.append(res)
            log.flush()
    (out / "summary.json").write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
    print(f"\n{done}개 빌드, {time.time() - began:.0f}초. 결과: {out}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--league", default="Covens")
    p.add_argument("--rank", type=int)
    p.add_argument("--limit", type=int, default=1)
    p.add_argument("--goal", choices=list(GOALS), default="balance")
    p.add_argument("--rounds", type=int, default=15)
    p.add_argument("--model", action="store_true", help="let the trained model say what to keep and what to try")
    p.add_argument("--held-out", action="store_true", help="only builds the model was not trained on")
    p.add_argument("--gems", action="store_true", help="after the tree, also try other support gems on the main skill")
    a = p.parse_args()
    main(a.league, a.rank, a.limit, a.goal, a.rounds, a.model, a.held_out, a.gems)

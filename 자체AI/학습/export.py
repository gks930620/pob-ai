"""Write the trained model out as plain numbers, so it runs without PyTorch (자체AI/모델/lite.py).

    python 자체AI/학습/export.py [--league Covens]

Reads data/<league>/학습/model.pt and writes 자체AI/모델/model.json, the file that goes into a release.
Also writes 자체AI/모델/usage.json: which support gems and unique items the top players of each skill use.
It holds the model's numbers, the names it knows (nodes, skills, ascendancies, weapon types) and the
counts over all builds. Nothing about a single character or account is in it.
Then both versions answer the same questions and the answers are compared.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "모델" / "model.json"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(OUT.parent))
from advisor import Advisor  # noqa: E402
from lite import LiteAdvisor  # noqa: E402
from model import read_rows  # noqa: E402


def short(x: float) -> float:
    return float(f"{x:.6g}")


class Asked:
    """Stands in for the PoB engine: hands out one build description and keeps the advice given back."""

    def __init__(self, description: dict):
        self.description, self.advice = json.dumps(description), None

    def run(self, code: str):
        if "describe" in code:
            return self.description
        self.advice = code


def usage(league: str) -> None:
    """Count what the top players use, per main skill and per ascendancy: support gems linked to the
    main skill, unique items worn and mastery effects chosen. Shares only, no characters. The suggestions (추천/recommend.py)
    try only what a fair share of them uses."""
    skills, ascs, everyone, masteries, builds = {}, {}, {}, {}, 0
    for line in (HERE.parent / "data" / league / "summary.jsonl").open(encoding="utf-8"):
        r = json.loads(line)
        info = r.get("info") or {}
        skill = info.get("mainSkill")
        if not info.get("real") or not skill:
            continue
        builds += 1
        uniques = {x["name"].split(", ")[0].removeprefix("Foulborn ") for x in r.get("items") or []
                   if x.get("rarity") == "UNIQUE" and x.get("name") and "Swap" not in (x.get("slot") or "")
                   and "Jewel" not in (x.get("slot") or "") and "Abyssal" not in (x.get("slot") or "")}
        supports = set()
        for g in r.get("skills") or []:
            if any(x["name"] == skill or skill.startswith(x["name"]) for x in g["gems"] if not x.get("support")):
                supports = {x["name"] for x in g["gems"] if x.get("support")}
                break
        chosen = {m["effect"] for m in (r.get("tree") or {}).get("masteries") or [] if m.get("effect")}
        for name in chosen:
            masteries[name] = masteries.get(name, 0) + 1
        for table, key in ((skills, skill), (ascs, info.get("ascendancy") or "?")):
            t = table.setdefault(key, {"n": 0, "supports": {}, "uniques": {}, "masteries": {}})
            t["n"] += 1
            if table is ascs:
                for name in chosen:
                    t["masteries"][name] = t["masteries"].get(name, 0) + 1
            for name in uniques:
                t["uniques"][name] = t["uniques"].get(name, 0) + 1
            if table is skills:
                for name in supports:
                    t["supports"][name] = t["supports"].get(name, 0) + 1
        for name in uniques:
            everyone[name] = everyone.get(name, 0) + 1
    def shares(t):   # leave out what a single player uses
        return {"n": t["n"], **{k: {name: short(c / t["n"]) for name, c in t[k].items() if c >= 2}
                                for k in ("supports", "uniques") if k in t}}
    out = {"builds": builds, "skills": {k: shares(t) for k, t in skills.items() if t["n"] >= 3},
           "ascs": {k: {"n": t["n"], "uniques": shares(t)["uniques"],
                        "masteries": {name: short(c / t["n"]) for name, c in t["masteries"].items() if c >= 2}}
                    for k, t in ascs.items() if t["n"] >= 3},
           # mastery effects are named by their first line, as bridge.tree() writes them
           "all": {"n": builds, "uniques": {name: short(c / builds) for name, c in everyone.items() if c >= 5},
                   "masteries": {name: short(c / builds) for name, c in masteries.items() if c >= 5}}}
    target = OUT.parent / "usage.json"
    target.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{target}: {target.stat().st_size / 1e3:.0f} KB, {builds} builds, {len(out['skills'])} skills")


def main(league: str) -> None:
    usage(league)
    folder = HERE.parent / "data" / league / "학습"
    blob = torch.load(folder / "model.pt", map_location="cpu")
    P = blob["priors"]
    out = {"trained": time.strftime("%Y-%m-%d", time.localtime((folder / "model.pt").stat().st_mtime)),
           "builds": P["nall"], "sizes": blob["sizes"], "vocabs": blob["vocabs"],
           "weights": {k: [[short(x) for x in row] for row in v.tolist()] if v.dim() == 2 else [short(x) for x in v.tolist()]
                       for k, v in blob["state"].items()},
           # counting: only what answering needs (averages of additions seen at least twice, and how many took a node)
           "priors": {"g": {k: [short(t[0] / t[2]), short(t[1] / t[2])] for k, t in P["g"].items() if k[0] == "a" and t[2] >= 2},
                      "pa": P["pa"], "pall": P["pall"], "na": P["na"], "nall": P["nall"]}}
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{OUT}: {OUT.stat().st_size / 1e6:.1f} MB, trained {out['trained']} on {out['builds']} builds")

    # the same questions to both
    nodes = json.loads((folder / "nodes.json").read_text(encoding="utf-8"))
    notable = {i for i, n in nodes.items() if n.get("type") == "Notable"}
    rows = [r for r in read_rows(folder / "scan.jsonl") if r["variant"] == 0]
    random.Random(1).shuffle(rows)
    full, lite, worst, same = Advisor(folder / "model.pt"), LiteAdvisor(OUT), 0.0, 0
    began = [0.0, 0.0]
    for r in rows[:20]:
        d = {"skill": r["skill"], "ascendancy": r["ascendancy"], "weapons": r["weapons"], "dps": r["dps"], "ehp": r["ehp"],
             "alloc": r["alloc"], "notables": [i for i in r["alloc"] if str(i) in notable],
             "adds": [{"id": c["id"], "pts": c["pts"], "notable": str(c["id"]) in notable} for c in r["adds"]]}
        answers = []
        for i, adviser in enumerate((full, lite)):
            e, t = Asked(d), time.time()
            adviser.advise(e)
            began[i] += time.time() - t
            args = json.loads("[" + e.advice.split("search.advise(nil, ", 1)[1].rsplit(")", 1)[0] + "]")
            answers.append((set(json.loads(args[0])), json.loads(args[1])))
        (s1, t1), (s2, t2) = answers
        same += len(s1 & s2) / max(len(s1 | s2), 1)
        assert t1.keys() == t2.keys(), "the two versions were asked about different nodes"
        worst = max([worst] + [abs(t1[k] - t2[k]) for k in t1])
    print(f"checked on 20 builds: candidate lists {same / 20:.1%} the same, largest difference in a preference {worst:.5f}")
    print(f"time per build: PyTorch {began[0] / 20:.2f}s, plain Python {began[1] / 20:.2f}s")
    if worst > 0.001 or same / 20 < 0.98:
        sys.exit("The plain version does not give the same answers. Do not ship this file.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--league", default="Covens")
    main(p.parse_args().league)

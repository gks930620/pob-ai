"""Write the trained model out as plain numbers, so it runs without PyTorch (자체AI/모델/lite.py).

    python 자체AI/학습/export.py [--league Covens]

Reads data/<league>/학습/model.pt and writes 자체AI/모델/model.json, the file that goes into a release.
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


def main(league: str) -> None:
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

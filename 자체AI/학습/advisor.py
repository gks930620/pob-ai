"""Let the trained model advise the search.

Before each round the model looks at the build and says two things:
  keep  - notables a top player would have here; the search may not remove them, even when
          Path of Building's numbers cannot see what they do
  try   - the additions most likely to raise the score; only these are calculated with PoB
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model import load, numbers  # noqa: E402


class Advisor:
    def __init__(self, path: Path, top: int = 40, keep: float = 0.5):
        self.model, self.V, self.P = load(path)
        self.top, self.keep = top, keep

    def _build(self, d: dict, haves: list[list[int]]):
        V, n = self.V, len(haves)
        width = max(len(h) for h in haves)
        have = torch.tensor([h + [0] * (width - len(h)) for h in haves])
        one = lambda v: torch.tensor([v] * n)
        return self.model.build(have, one(V["skill"](d["skill"])), one(V["asc"](d["ascendancy"])),
                                one(V["weapon"](d["weapons"][0])), one(V["weapon"](d["weapons"][1])),
                                torch.tensor([numbers(d, len(h)) for h in haves]))

    def advise(self, engine) -> dict:
        d = json.loads(engine.run("return search.describe(6)"))
        V = self.V
        have = [V["node"](i) for i in d["alloc"]]
        with torch.no_grad():
            # try: rank every reachable addition by the gain the model expects, in total and per point
            shortlist = []
            if d["adds"]:
                h = self._build(d, [have])
                cand = torch.tensor([V["node"](c["id"]) for c in d["adds"]])
                pts = torch.tensor([float(c["pts"]) for c in d["adds"]])
                prior = torch.tensor([self.P.gain("a", d["skill"], c["id"]) for c in d["adds"]])
                gain = self.model.gains(h.expand(len(cand), -1), cand, torch.zeros(len(cand)), pts / 6, prior).sum(1)
                k = min(self.top, len(cand))
                picked = set(gain.topk(k).indices.tolist()) | set((gain / pts).topk(k).indices.tolist())
                shortlist = [d["adds"][i]["id"] for i in picked]
            # keep: hide each notable in turn and ask whether the build would want it back
            protect = []
            if d["notables"]:
                haves = [[x for x in have if x != V["node"](n)] for n in d["notables"]]
                h = self._build(d, haves)
                prior = torch.tensor([self.P.want(d["ascendancy"], n) for n in d["notables"]])
                want = torch.sigmoid(self.model.wants(h, torch.tensor([V["node"](n) for n in d["notables"]]), prior))
                protect = [n for n, w in zip(d["notables"], want.tolist()) if w >= self.keep and V["node"](n)]
        engine.run(f"return search.advise({json.dumps(json.dumps(protect))}, {json.dumps(json.dumps(shortlist))})")
        return {"protect": len(protect), "notables": len(d["notables"]), "shortlist": len(shortlist), "adds": len(d["adds"])}

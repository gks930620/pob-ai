"""Let the trained model advise the search.

Before each round the model looks at the build and says two things:
  taste - for every notable the build has or could take, how likely a top player with this build
          takes it. The search adds this to Path of Building's score as a bonus, so a notable
          players value (extra projectiles, leech, ...) is only dropped for a clearly better one.
  try   - the additions worth calculating with PoB: the model's best guesses plus the ones plain
          counting ranks highest, so a wrong guess by the model does not hide a good change
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model import load, numbers  # noqa: E402


class Advisor:
    def __init__(self, path: Path, top: int = 40, counted: int = 30):
        self.model, self.V, self.P = load(path)
        self.top, self.counted = top, counted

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
                counted = prior.sum(1)
                c = min(self.counted, len(cand))
                picked = set(gain.topk(k).indices.tolist()) | set((gain / pts).topk(k).indices.tolist()) \
                    | set(counted.topk(c).indices.tolist()) | set((counted / pts).topk(c).indices.tolist())
                shortlist = [d["adds"][i]["id"] for i in picked]
            taste = {}
            # notables the build has: hide each in turn and ask whether the build would want it back
            known = [n for n in d["notables"] if V["node"](n)]
            if known:
                haves = [[x for x in have if x != V["node"](n)] for n in known]
                h = self._build(d, haves)
                prior = torch.tensor([self.P.want(d["ascendancy"], n) for n in known])
                want = torch.sigmoid(self.model.wants(h, torch.tensor([V["node"](n) for n in known]), prior))
                taste.update({str(n): w - 0.5 for n, w in zip(known, want.tolist())})
            # notables it could take: ask with the build as it is
            open_ = [c["id"] for c in d["adds"] if V["node"](c["id"]) and c.get("notable")]
            if open_:
                h = self._build(d, [have]).expand(len(open_), -1)
                prior = torch.tensor([self.P.want(d["ascendancy"], n) for n in open_])
                want = torch.sigmoid(self.model.wants(h, torch.tensor([V["node"](n) for n in open_]), prior))
                taste.update({str(n): w - 0.5 for n, w in zip(open_, want.tolist())})
        engine.run(f"return search.advise(nil, {json.dumps(json.dumps(shortlist))}, {json.dumps(json.dumps(taste))})")
        return {"taste": len(taste), "shortlist": len(shortlist), "adds": len(d["adds"])}

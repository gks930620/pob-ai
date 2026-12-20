"""Run the trained model without PyTorch, so it works on any PC with the files of a release.

    model.json   the model written out as plain numbers (made by 자체AI/학습/export.py)
    LiteAdvisor  gives the search the same advice as 자체AI/학습/advisor.py, calculated in plain Python
    find()       the adviser a program should use: the newest model trained on this PC when PyTorch
                 is installed, otherwise the model.json that came with the program

The arithmetic is the one in 자체AI/학습/model.py (BuildModel); export.py checks that both give the same answers.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL = HERE / "model.json"


def dot(a, b) -> float:
    return sum(map(float.__mul__, a, b))


class Layer:
    """y = W x + b, where the first part of x (the build) is the same for many questions and is worked out once."""

    def __init__(self, weight, bias, shared: int):
        self.head = [row[:shared] for row in weight]
        self.tail = [row[shared:] for row in weight]
        self.bias = bias

    def start(self, h):
        return [dot(w, h) + b for w, b in zip(self.head, self.bias)]

    def finish(self, started, rest):
        return [max(s + dot(w, rest), 0.0) for s, w in zip(started, self.tail)]   # with the ReLU that follows


class LiteAdvisor:
    def __init__(self, path: Path = MODEL, top: int = 40, counted: int = 30):
        blob = json.loads(Path(path).read_text(encoding="utf-8"))
        self.w, self.V, self.P = blob["weights"], blob["vocabs"], blob["priors"]
        self.trained = blob.get("trained", "")
        self.top, self.counted = top, counted
        w = self.w
        self.gain0 = Layer(w["gain.0.weight"], w["gain.0.bias"], len(w["trunk.3.bias"]))
        self.wanted0 = Layer(w["wanted.0.weight"], w["wanted.0.bias"], len(w["trunk.3.bias"]))

    def number(self, kind: str, name) -> int:
        return self.V[kind].get(str(name), 0)

    # what plain counting says (Priors.gain and Priors.want of model.py, without the leave-one-out part)
    def prior_gain(self, skill: str, node) -> list[float]:
        return self.P["g"].get(f"a|{skill}|{node}") or self.P["g"].get(f"a||{node}") or [0.0, 0.0]

    def prior_want(self, asc: str, node) -> list[float]:
        na, nall = self.P["na"].get(asc, 0), self.P["nall"]
        return [self.P["pa"].get(f"{asc}|{node}", 0) / na if na > 0 else 0.0,
                self.P["pall"].get(str(node), 0) / nall if nall > 0 else 0.0]

    def build(self, d: dict, have: list[int], count: int) -> list[float]:
        """One vector for the build. have: node numbers; 0 (a node never seen in training) is left out of the average."""
        w, dim = self.w, len(self.w["have.weight"][0])
        known = [n for n in have if n]
        mean = [0.0] * dim
        for n in known:
            mean = list(map(float.__add__, mean, w["have.weight"][n]))
        if known:
            mean = [x / len(known) for x in mean]
        nums = [math.log10(max(d.get("dps") or 1, 1)) / 8, math.log10(max(d.get("ehp") or 1, 1)) / 6, count / 130]
        x = (mean + w["skill.weight"][self.number("skill", d["skill"])] + w["asc.weight"][self.number("asc", d["ascendancy"])]
             + w["weapon.weight"][self.number("weapon", d["weapons"][0])] + w["weapon.weight"][self.number("weapon", d["weapons"][1])] + nums)
        h = [max(dot(r, x) + b, 0.0) for r, b in zip(w["trunk.0.weight"], w["trunk.0.bias"])]
        return [max(dot(r, h) + b, 0.0) for r, b in zip(w["trunk.3.weight"], w["trunk.3.bias"])]

    def want(self, started, node: int, prior: list[float]) -> float:
        """How likely a top player with this build takes the node, 0..1. started: wanted0.start(build vector)."""
        w = self.w
        f = [math.log(p / (1 - p)) for p in (min(max(x, 0.01), 0.99) for x in prior)]
        x = self.wanted0.finish(started, w["cand.weight"][node] + f)
        z = dot(w["wanted.3.weight"][0], x) + w["wanted.3.bias"][0] + dot(w["wskip.weight"][0], f) + w["wskip.bias"][0]
        return 1 / (1 + math.exp(-z))

    def advise(self, engine) -> dict:
        d = json.loads(engine.run("return search.describe(6)"))
        w = self.w
        have = [self.number("node", i) for i in d["alloc"]]
        h = self.build(d, have, len(have))
        shortlist = []
        if d["adds"]:
            # try: rank every reachable addition by the gain the model expects, in total and per point
            started = self.gain0.start(h)
            gain, counted, pts = [], [], []
            for c in d["adds"]:
                prior = self.prior_gain(d["skill"], c["id"])
                x = self.gain0.finish(started, w["cand.weight"][self.number("node", c["id"])] + [0.0, float(c["pts"]) / 6] + prior)
                gain.append(sum(prior) + sum(dot(r, x) + b for r, b in zip(w["gain.3.weight"], w["gain.3.bias"])))
                counted.append(sum(prior))
                pts.append(float(c["pts"]))
            best = lambda values, k: sorted(range(len(values)), key=lambda i: -values[i])[:k]
            picked = set(best(gain, self.top)) | set(best([g / p for g, p in zip(gain, pts)], self.top)) \
                | set(best(counted, self.counted)) | set(best([g / p for g, p in zip(counted, pts)], self.counted))
            shortlist = [d["adds"][i]["id"] for i in sorted(picked)]
        taste = {}
        # notables the build has: hide each in turn and ask whether the build would want it back
        for n in d["notables"]:
            number = self.number("node", n)
            if number:
                rest = [x for x in have if x != number]
                started = self.wanted0.start(self.build(d, rest, len(rest)))
                taste[str(n)] = self.want(started, number, self.prior_want(d["ascendancy"], n)) - 0.5
        # notables it could take: ask with the build as it is
        started = self.wanted0.start(h)
        for c in d["adds"]:
            number = self.number("node", c["id"])
            if number and c.get("notable"):
                taste[str(c["id"])] = self.want(started, number, self.prior_want(d["ascendancy"], c["id"])) - 0.5
        engine.run(f"return search.advise(nil, {json.dumps(json.dumps(shortlist))}, {json.dumps(json.dumps(taste))})")
        return {"taste": len(taste), "shortlist": len(shortlist), "adds": len(d["adds"])}


def find(own: Path = HERE.parent):
    """(adviser, where it came from) or (None, why not). own: the 자체AI folder."""
    why = "no model"
    trained = sorted(own.glob("data/*/학습/model.pt"), key=lambda p: p.stat().st_mtime, reverse=True)
    if trained:  # a PC that trains its own model: use the newest one
        try:
            sys.path.insert(0, str(own / "학습"))
            from advisor import Advisor
            return Advisor(trained[0]), str(trained[0])
        except Exception as ex:  # no PyTorch, or a model from an older version
            why = repr(ex)[:150]
    if MODEL.exists():
        try:
            return LiteAdvisor(MODEL), str(MODEL)
        except Exception as ex:
            why = repr(ex)[:150]
    return None, why

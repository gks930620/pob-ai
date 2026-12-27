"""The model: a small neural network that looks at a build and one passive node.

It answers two questions about that node:
  gain   - if this node is added (or removed), how do damage and toughness change?
           learned from Path of Building's answers (scan.jsonl)
  wanted - would a top player with this build have taken this node?
           learned from the top builds themselves, by hiding some of their nodes

A build is described by its ascendancy, main skill, weapon types and the passive nodes it has.
Every one of those is turned into a list of numbers (an "embedding") that the training adjusts.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import torch
from torch import nn


class Vocab:
    """Gives every name a number. 0 is kept for names never seen in training."""

    def __init__(self, names=()):
        self.index = {}
        for n in names:
            self.add(n)

    def add(self, name) -> int:
        name = str(name)
        if name not in self.index:
            self.index[name] = len(self.index) + 1
        return self.index[name]

    def __call__(self, name) -> int:
        return self.index.get(str(name), 0)

    def __len__(self) -> int:
        return len(self.index) + 1


class BuildModel(nn.Module):
    def __init__(self, nodes: int, skills: int, ascs: int, weapons: int, dim: int = 32, hidden: int = 128, drop: float = 0.2):
        super().__init__()
        self.have = nn.EmbeddingBag(nodes, dim, mode="mean", padding_idx=0)  # nodes the build already has
        self.cand = nn.Embedding(nodes, dim)                                 # the node being asked about
        self.skill = nn.Embedding(skills, dim)
        self.asc = nn.Embedding(ascs, dim)
        self.weapon = nn.Embedding(weapons, dim // 2)
        self.trunk = nn.Sequential(nn.Linear(dim * 4 + 3, hidden), nn.ReLU(), nn.Dropout(drop),
                                   nn.Linear(hidden, hidden), nn.ReLU())
        # Both answers start from what plain counting says (the "prior") and learn only the correction.
        self.gain = nn.Sequential(nn.Linear(hidden + dim + 4, hidden), nn.ReLU(), nn.Dropout(drop), nn.Linear(hidden, 2))
        self.wanted = nn.Sequential(nn.Linear(hidden + dim + 2, hidden), nn.ReLU(), nn.Dropout(drop), nn.Linear(hidden, 1))
        self.wskip = nn.Linear(2, 1)
        for last in (self.gain[-1], self.wanted[-1]):
            nn.init.zeros_(last.weight)
            nn.init.zeros_(last.bias)
        with torch.no_grad():
            self.wskip.weight.copy_(torch.tensor([[1.0, 0.3]]))
            self.wskip.bias.zero_()

    def build(self, have, skill, asc, w1, w2, nums):
        """have: (B, L) node numbers padded with 0. Returns one vector per build."""
        x = torch.cat([self.have(have), self.skill(skill), self.asc(asc), self.weapon(w1), self.weapon(w2), nums], dim=1)
        return self.trunk(x)

    def gains(self, h, cand, kind, pts, prior):
        """kind: 0 add, 1 remove. prior: (N, 2) the average change counted from the data.
        Returns (N, 2): change in log damage, change in log toughness."""
        x = torch.cat([h, self.cand(cand), kind.unsqueeze(1), pts.unsqueeze(1), prior], dim=1)
        return prior + self.gain(x)

    def wants(self, h, cand, prior):
        """prior: (N, 2) share of same-ascendancy players and of all players who took the node."""
        f = torch.logit(prior.clamp(0.01, 0.99))
        return (self.wanted(torch.cat([h, self.cand(cand), f], dim=1)) + self.wskip(f)).squeeze(1)


def numbers(row: dict, count: int | None = None) -> list[float]:
    """The few plain numbers the model gets about a build."""
    return [math.log10(max(row.get("dps") or 1, 1)) / 8, math.log10(max(row.get("ehp") or 1, 1)) / 6,
            (count if count is not None else len(row["alloc"])) / 130]


class Priors:
    """Plain counting, used as the starting point of both answers.

    When training, the build being learned from is left out of the counts ("exclude"), otherwise
    the model would learn to trust counts that already contain the answer."""

    def __init__(self):
        self.g = {}          # "kind|skill|id" and "kind||id" -> [sum d, sum e, n]
        self.g_rank = {}     # rank -> the same, only that build's part
        self.pa, self.pall, self.na = {}, {}, {}   # "asc|id", "id", "asc" -> number of real builds
        self.nall = 0
        self.real = {}       # rank -> [asc, [ids]]

    @staticmethod
    def _add(table, key, d, e):
        t = table.setdefault(key, [0.0, 0.0, 0])
        t[0] += d; t[1] += e; t[2] += 1

    def fit(self, rows):
        for r in rows:
            mine = self.g_rank.setdefault(r["rank"], {})
            for kind, key in (("a", "adds"), ("r", "removes")):
                for c in r[key]:
                    for k in (f"{kind}|{r['skill']}|{c['id']}", f"{kind}||{c['id']}"):
                        self._add(self.g, k, c["d"], c["e"])
                        self._add(mine, k, c["d"], c["e"])
            if r["variant"] == 0:
                ids = sorted({str(i) for i in r["alloc"]})
                self.real[r["rank"]] = [r["ascendancy"], ids]
                self.na[r["ascendancy"]] = self.na.get(r["ascendancy"], 0) + 1
                self.nall += 1
                for i in ids:
                    self.pa[f"{r['ascendancy']}|{i}"] = self.pa.get(f"{r['ascendancy']}|{i}", 0) + 1
                    self.pall[i] = self.pall.get(i, 0) + 1
        return self

    def gain(self, kind: str, skill: str, node, exclude: str | None = None) -> list[float]:
        mine = self.g_rank.get(exclude, {}) if exclude else {}
        for k in (f"{kind}|{skill}|{node}", f"{kind}||{node}"):
            t, m = self.g.get(k), mine.get(k)
            if not t:
                continue
            d, e, n = t[0] - (m[0] if m else 0), t[1] - (m[1] if m else 0), t[2] - (m[2] if m else 0)
            if n >= 2:
                return [d / n, e / n]
        return [0.0, 0.0]

    def want(self, asc: str, node, exclude: str | None = None) -> list[float]:
        node = str(node)
        a, al, na, nall = self.pa.get(f"{asc}|{node}", 0), self.pall.get(node, 0), self.na.get(asc, 0), self.nall
        if exclude in self.real:
            ea, eids = self.real[exclude]
            nall -= 1
            mine = node in set(eids)
            al -= mine
            if ea == asc:
                na -= 1
                a -= mine
        return [a / na if na > 0 else 0.0, al / nall if nall > 0 else 0.0]

    def dump(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k != "g_rank"}

    @classmethod
    def from_dump(cls, d: dict) -> "Priors":
        p = cls()
        p.__dict__.update(d)
        return p


def save(path: Path, model: BuildModel, vocabs: dict, sizes: dict, priors: Priors) -> None:
    torch.save({"state": model.state_dict(), "sizes": sizes, "priors": priors.dump(),
                "vocabs": {k: v.index for k, v in vocabs.items()}}, path)


def load(path: Path):
    blob = torch.load(path, map_location="cpu")
    vocabs = {}
    for k, index in blob["vocabs"].items():
        v = Vocab()
        v.index = index
        vocabs[k] = v
    model = BuildModel(**blob["sizes"])
    model.load_state_dict(blob["state"])
    model.eval()
    return model, vocabs, Priors.from_dump(blob["priors"])


def read_rows(path: Path) -> list[dict]:
    rows = []
    for line in path.open(encoding="utf-8"):
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass   # an empty line, or the last one cut short when a scan was closed
    return rows

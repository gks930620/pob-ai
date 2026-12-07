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
        self.gain = nn.Sequential(nn.Linear(hidden + dim + 2, hidden), nn.ReLU(), nn.Dropout(drop), nn.Linear(hidden, 2))
        self.wanted = nn.Sequential(nn.Linear(hidden + dim, hidden), nn.ReLU(), nn.Dropout(drop), nn.Linear(hidden, 1))

    def build(self, have, skill, asc, w1, w2, nums):
        """have: (B, L) node numbers padded with 0. Returns one vector per build."""
        x = torch.cat([self.have(have), self.skill(skill), self.asc(asc), self.weapon(w1), self.weapon(w2), nums], dim=1)
        return self.trunk(x)

    def gains(self, h, cand, kind, pts):
        """kind: 0 add, 1 remove. Returns (N, 2): change in log damage, change in log toughness."""
        return self.gain(torch.cat([h, self.cand(cand), kind.unsqueeze(1), pts.unsqueeze(1)], dim=1))

    def wants(self, h, cand):
        return self.wanted(torch.cat([h, self.cand(cand)], dim=1)).squeeze(1)


def numbers(row: dict, count: int | None = None) -> list[float]:
    """The few plain numbers the model gets about a build."""
    return [math.log10(max(row.get("dps") or 1, 1)) / 8, math.log10(max(row.get("ehp") or 1, 1)) / 6,
            (count if count is not None else len(row["alloc"])) / 130]


def save(path: Path, model: BuildModel, vocabs: dict, sizes: dict) -> None:
    torch.save({"state": model.state_dict(), "sizes": sizes,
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
    return model, vocabs


def read_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]

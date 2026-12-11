"""Train the model and check it honestly.

    python 자체AI/학습/train.py [--league Covens] [--epochs 30]

Reads data/<league>/학습/scan.jsonl. One build in five is set aside and never shown during
training; the model is then tested on those. Its answers are compared with plain counting
("what did this node do on average", "how many players of this ascendancy take this node").
A model that cannot beat counting has learned nothing, and the report says so.

Writes data/<league>/학습/model.pt and data/<league>/학습/결과.md.
"""
from __future__ import annotations

import argparse
import random
import time
import zlib
from collections import defaultdict
from pathlib import Path

import torch
from torch import nn

from model import BuildModel, Priors, Vocab, numbers, read_rows, save

DATA = Path(__file__).resolve().parent.parent / "data"


def held_out(rank: str) -> bool:
    return zlib.crc32(rank.encode()) % 5 == 0


def pad(lists: list[list[int]]) -> torch.Tensor:
    width = max(len(x) for x in lists)
    return torch.tensor([x + [0] * (width - len(x)) for x in lists])


def build_tensors(rows, V, haves=None):
    haves = haves or [[V["node"](i) for i in r["alloc"]] for r in rows]
    return (pad(haves),
            torch.tensor([V["skill"](r["skill"]) for r in rows]),
            torch.tensor([V["asc"](r["ascendancy"]) for r in rows]),
            torch.tensor([V["weapon"](r["weapons"][0]) for r in rows]),
            torch.tensor([V["weapon"](r["weapons"][1]) for r in rows]),
            torch.tensor([numbers(r, len(h)) for r, h in zip(rows, haves)]))


def gain_batch(rows, V, P, leave_out: bool):
    """Every scanned change of these build states: which state, which node, add/remove, points,
    the counted average, PoB's answer."""
    which, cand, kind, pts, prior, target = [], [], [], [], [], []
    for n, r in enumerate(rows):
        for k, key in ((0.0, "adds"), (1.0, "removes")):
            for c in r[key]:
                which.append(n)
                cand.append(V["node"](c["id"]))
                kind.append(k)
                pts.append(c["pts"] / 6)
                prior.append(P.gain("ar"[int(k)], r["skill"], c["id"], r["rank"] if leave_out else None))
                target.append([c["d"], c["e"]])
    return (torch.tensor(which), torch.tensor(cand), torch.tensor(kind), torch.tensor(pts),
            torch.tensor(prior), torch.tensor(target))


def hide(full: list[int], rng: random.Random, share: float | None = None):
    """Hide part of a real build's nodes. Returns (what is left, what was hidden)."""
    share = share if share is not None else rng.uniform(0.05, 0.4)
    nodes = full[:]
    rng.shuffle(nodes)
    cut = max(1, int(len(nodes) * share))
    return nodes[cut:], nodes[:cut]


def spearman(a: torch.Tensor, b: torch.Tensor) -> float:
    if len(a) < 3:
        return 0.0
    ra, rb = a.argsort().argsort().float(), b.argsort().argsort().float()
    ra, rb = ra - ra.mean(), rb - rb.mean()
    return float((ra * rb).sum() / (ra.norm() * rb.norm() + 1e-9))


def main(league: str, epochs: int, seed: int) -> None:
    folder = DATA / league / "학습"
    rows = read_rows(folder / "scan.jsonl")
    random.seed(seed)
    torch.manual_seed(seed)
    train = [r for r in rows if not held_out(r["rank"])]
    test = [r for r in rows if held_out(r["rank"])]
    print(f"build states: {len(train)} to learn from, {len(test)} set aside "
          f"({len({r['rank'] for r in train})} / {len({r['rank'] for r in test})} builds)")

    V = {"node": Vocab(), "skill": Vocab(), "asc": Vocab(), "weapon": Vocab()}
    for r in train:  # names seen only in the set-aside builds stay unknown, as they would be in real use
        for i in r["alloc"]:
            V["node"].add(i)
        for c in r["adds"] + r["removes"]:
            V["node"].add(c["id"])
        V["skill"].add(r["skill"])
        V["asc"].add(r["ascendancy"])
        for w in r["weapons"]:
            V["weapon"].add(w)
    sizes = dict(nodes=len(V["node"]), skills=len(V["skill"]), ascs=len(V["asc"]), weapons=len(V["weapon"]))
    model = BuildModel(**sizes)
    P = Priors().fit(train)
    popular = [V["node"](i) for i, _ in sorted(P.pall.items(), key=lambda kv: -kv[1])[:800]]
    opt = torch.optim.AdamW(model.parameters(), lr=2e-3, weight_decay=1e-3)
    huber, bce = nn.SmoothL1Loss(beta=0.05), nn.BCEWithLogitsLoss()

    real = [r for r in train if r["variant"] == 0]           # the builds as their players made them
    real_nodes = [[V["node"](i) for i in r["alloc"]] for r in real]
    all_nodes = list(range(1, len(V["node"])))
    ids_of = {n: i for i, n in V["node"].index.items()}
    rng = random.Random(seed)
    began = time.time()
    for epoch in range(1, epochs + 1):
        model.train()
        random.shuffle(train)
        total_gain = total_want = 0.0
        for at in range(0, len(train), 16):
            batch = train[at:at + 16]
            h = model.build(*build_tensors(batch, V))
            which, cand, kind, pts, prior, target = gain_batch(batch, V, P, True)
            loss_gain = huber(model.gains(h[which], cand, kind, pts, prior), target)

            # the imitation lesson: hide some nodes of real builds, ask which ones belong
            picks = rng.sample(range(len(real)), min(16, len(real)))
            left, which2, cand2, label, prior2 = [], [], [], [], []
            for n, p in enumerate(picks):
                keep, hidden = hide(real_nodes[p], rng)
                left.append(keep)
                own = set(real_nodes[p])
                # wrong answers: half any node, half nodes many players take (the hard ones)
                pool = rng.sample(all_nodes, min(len(all_nodes), len(hidden) * 2)) + \
                    rng.sample(popular, min(len(popular), len(hidden) * 2))
                others = [x for x in pool if x not in own]
                for x, y in [(x, 1.0) for x in hidden] + [(x, 0.0) for x in others]:
                    which2.append(n); cand2.append(x); label.append(y)
                    prior2.append(P.want(real[p]["ascendancy"], ids_of[x], real[p]["rank"]))
            sub = [real[p] for p in picks]
            h2 = model.build(*build_tensors(sub, V, left))
            loss_want = bce(model.wants(h2[torch.tensor(which2)], torch.tensor(cand2), torch.tensor(prior2)),
                            torch.tensor(label))

            loss = loss_gain * 10 + loss_want
            opt.zero_grad()
            loss.backward()
            opt.step()
            total_gain += loss_gain.item(); total_want += loss_want.item()
        steps = max(1, (len(train) + 15) // 16)
        if epoch % 5 == 0 or epoch == 1:
            print(f"  epoch {epoch}: gain error {total_gain / steps:.4f}, imitation error {total_want / steps:.3f} "
                  f"({time.time() - began:.0f}s)", flush=True)

    save(folder / "model.pt", model, V, sizes, P)
    report = evaluate(model, V, P, train, test, seed)
    (folder / "결과.md").write_text(report, encoding="utf-8")
    print(report)


def evaluate(model, V, P, train, test, seed) -> str:
    model.eval()
    lines = ["# 학습 결과", "",
             f"학습에 쓴 빌드 {len({r['rank'] for r in train})}개, 시험용으로 따로 둔 빌드 {len({r['rank'] for r in test})}개. "
             "아래 숫자는 모두 모델이 한 번도 보지 못한 시험용 빌드에서 잰 것입니다.", ""]
    if not test:
        return "\n".join(lines + ["시험용 빌드가 없습니다."])

    # ---- question 1: which additions does PoB score highest? --------------------------------
    mean_all, mean_skill = defaultdict(list), defaultdict(list)
    for r in train:
        for c in r["adds"]:
            mean_all[c["id"]].append(c["d"] + c["e"])
            mean_skill[(r["skill"], c["id"])].append(c["d"] + c["e"])
    avg = lambda xs: sum(xs) / len(xs)
    rho_m, rho_b, hit_m, hit_b, n = 0.0, 0.0, 0.0, 0.0, 0
    with torch.no_grad():
        for r in test:
            if len(r["adds"]) < 30:
                continue
            h = model.build(*build_tensors([r], V))
            cand = torch.tensor([V["node"](c["id"]) for c in r["adds"]])
            pts = torch.tensor([c["pts"] / 6 for c in r["adds"]])
            prior = torch.tensor([P.gain("a", r["skill"], c["id"]) for c in r["adds"]])
            pred = model.gains(h.expand(len(cand), -1), cand, torch.zeros(len(cand)), pts, prior).sum(1)
            true = torch.tensor([c["d"] + c["e"] for c in r["adds"]])
            base = torch.tensor([avg(mean_skill.get((r["skill"], c["id"])) or mean_all.get(c["id"]) or [0.0]) for c in r["adds"]])
            best = set(true.topk(10).indices.tolist())
            rho_m += spearman(pred, true); rho_b += spearman(base, true)
            hit_m += len(best & set(pred.topk(30).indices.tolist())) / 10
            hit_b += len(best & set(base.topk(30).indices.tolist())) / 10
            n += 1
    n = max(n, 1)
    lines += ["## 1. 찍으면 점수가 얼마나 오를지 맞히기 (PoB 계산기에게 배운 것)", "",
              "빌드마다 찍을 수 있는 후보가 400개쯤 있습니다. PoB가 실제로 계산한 상위 10개 중 몇 개가 "
              "예측 상위 30개 안에 들어갔는지 봅니다. 높을수록 좋습니다.", "",
              "| | 상위 10개 중 찾은 비율 | 순위가 맞는 정도 (-1~1) |", "|---|---|---|",
              f"| 모델 | {100 * hit_m / n:.0f}% | {rho_m / n:.2f} |",
              f"| 세기만 한 것 (그 노드의 평균 효과) | {100 * hit_b / n:.0f}% | {rho_b / n:.2f} |",
              f"| 아무거나 30개 고르기 | 약 {100 * 30 / 400:.0f}% | 0.00 |", ""]

    # ---- question 2: which nodes would the player have taken? -------------------------------
    pop_asc, pop_all, seen_asc = defaultdict(int), defaultdict(int), defaultdict(int)
    for r in train:
        if r["variant"] == 0:
            seen_asc[r["ascendancy"]] += 1
            for i in r["alloc"]:
                pop_asc[(r["ascendancy"], i)] += 1
                pop_all[i] += 1
    everyone = max(sum(seen_asc.values()), 1)
    rng = random.Random(seed + 1)
    ids = list(V["node"].index)                       # node ids as text
    num = torch.tensor([V["node"](i) for i in ids])
    found_m = found_b = total = 0
    with torch.no_grad():
        for r in test:
            if r["variant"] != 0:
                continue
            keep, hidden = hide([str(i) for i in r["alloc"]], rng, 0.2)
            hidden = {x for x in hidden if V["node"](x)}       # nodes the model has never seen cannot be asked for
            if not hidden:
                continue
            kept = set(keep)
            h = model.build(*build_tensors([r], V, [[V["node"](i) for i in keep]]))
            score = model.wants(h.expand(len(num), -1), num, torch.tensor([P.want(r["ascendancy"], i) for i in ids]))
            seen = max(seen_asc.get(r["ascendancy"], 0), 1)
            base = torch.tensor([pop_asc.get((r["ascendancy"], int(i)), 0) / seen + 0.01 * pop_all.get(int(i), 0) / everyone for i in ids])
            block = torch.tensor([i in kept for i in ids])
            score[block] = -1e9; base[block] = -1e9
            k = len(hidden) * 2
            found_m += len(hidden & {ids[j] for j in score.topk(k).indices.tolist()})
            found_b += len(hidden & {ids[j] for j in base.topk(k).indices.tolist()})
            total += len(hidden)
    total = max(total, 1)
    lines += ["## 2. 상위 유저가 찍었을 노드 맞히기 (사람에게 배운 것)", "",
              "실제 빌드에서 노드 20%를 가리고, 가린 것을 모델이 다시 찾아내는지 봅니다. "
              "가린 개수의 2배만큼 고르게 했을 때 맞힌 비율입니다.", "",
              "| | 가린 노드를 찾은 비율 |", "|---|---|",
              f"| 모델 | {100 * found_m / total:.0f}% |",
              f"| 세기만 한 것 (같은 전직이 많이 찍는 노드) | {100 * found_b / total:.0f}% |", ""]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--league", default="Covens")
    p.add_argument("--epochs", type=int, default=30)
    p.add_argument("--seed", type=int, default=1)
    a = p.parse_args()
    main(a.league, a.epochs, a.seed)

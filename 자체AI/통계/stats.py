"""Count what the top characters actually use. No learning yet: just counting.

    python 자체AI/통계/stats.py [--league Covens] [--min 5]

Reads data/<league>/summary.jsonl (made by 정리/to_pob.py) and writes
data/<league>/통계.md: which ascendancies and main skills are played, and for each main
skill the support gems, unique items and keystones its players use most.

This is also the yardstick for the learning steps that follow: a trained model that cannot
beat "pick what most players of this skill picked" has not learned anything.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"


def usable(row: dict) -> bool:
    """Leave out characters that are not a real build: stripped of gear, or nothing to calculate."""
    worn = [i for i in row["items"] if i.get("slot") and "Swap" not in i["slot"] and "Flask" not in i["slot"]]
    return len(worn) >= 8 and bool(row["info"].get("mainSkill")) and len(row.get("nodes", [])) >= 80


def main_group(row: dict) -> list[dict]:
    for g in row["skills"]:
        if g.get("main"):
            return g["gems"]
    return []


def top(counter: Counter, total: int, n: int = 8) -> str:
    return ", ".join(f"{name} {100 * c // total}%" for name, c in counter.most_common(n) if 100 * c // total >= 5) or "-"


def main(league: str, least: int) -> None:
    folder = DATA / league
    rows = [json.loads(line) for line in (folder / "summary.jsonl").open(encoding="utf-8") if line.strip()]
    good = [r for r in rows if usable(r)]
    out = [f"# {league} 상위 빌드 통계", "",
           f"모은 빌드 {len(rows)}개 중 쓸 수 있는 빌드 {len(good)}개 기준입니다. "
           f"(장비를 벗겨 두었거나 계산할 스킬이 없는 캐릭터 {len(rows) - len(good)}개 제외)", ""]

    asc = Counter(r["tree"].get("ascendancy") or r["class"] for r in good)
    out += ["## 전직", "", "| 전직 | 수 | 비율 |", "|---|---|---|"]
    out += [f"| {a} | {c} | {100 * c // len(good)}% |" for a, c in asc.most_common(20)]

    by_skill = defaultdict(list)
    for r in good:
        by_skill[r["info"]["mainSkill"]].append(r)
    out += ["", "## 주 스킬", "", "| 주 스킬 | 수 | 비율 | 많이 하는 전직 |", "|---|---|---|---|"]
    ordered = sorted(by_skill.items(), key=lambda kv: -len(kv[1]))
    for skill, rs in ordered[:30]:
        who = Counter(r["tree"].get("ascendancy") or r["class"] for r in rs)
        out.append(f"| {skill} | {len(rs)} | {100 * len(rs) // len(good)}% | {top(who, len(rs), 3)} |")

    out += ["", "## 스킬별로 많이 쓰는 것", "", f"{least}명 이상이 쓰는 스킬만 나옵니다. 숫자는 그 스킬 유저 중 쓰는 사람의 비율입니다."]
    for skill, rs in ordered:
        if len(rs) < least:
            continue
        supports, uniques, keystones = Counter(), Counter(), Counter()
        for r in rs:
            supports.update({g["name"] for g in main_group(r) if g.get("support")})
            uniques.update({i["name"].split(",")[0] for i in r["items"] if i.get("rarity") == "UNIQUE" and "Flask" not in (i.get("slot") or "")})
            keystones.update(set(r["tree"].get("keystones") or []))
        dps = sorted(r["stats"].get("CombinedDPS") or r["stats"].get("TotalDPS") or 0 for r in rs)
        life = sorted((r["stats"].get("Life") or 0) + (r["stats"].get("EnergyShield") or 0) for r in rs)
        out += ["", f"### {skill} ({len(rs)}명)", "",
                f"- 보조 젬: {top(supports, len(rs))}",
                f"- 고유 아이템: {top(uniques, len(rs))}",
                f"- 키스톤: {top(keystones, len(rs))}",
                f"- 중간값: PoB 표시 DPS {dps[len(dps) // 2]:,.0f}, 생명력+보호막 {life[len(life) // 2]:,.0f}"]
    out += ["", "주의: DPS는 가져온 직후의 PoB 기본 설정으로 계산한 값입니다(플라스크·충전·보스 설정 없음). "
                "빌드끼리 비교하는 용도로만 보세요."]
    target = folder / "통계.md"
    target.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"{target}: {len(good)} builds, {len(by_skill)} main skills")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--league", default="Covens")
    p.add_argument("--min", type=int, default=5, dest="least", help="skills with fewer players are left out of the detail part")
    a = p.parse_args()
    main(a.league, a.least)

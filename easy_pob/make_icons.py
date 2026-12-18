"""Item and gem pictures for Easy PoB: name -> address of the game's own picture.

Reads the characters collected by 자체AI/수집 (their items carry the picture address the official
site gives) and writes web/icons.json. Only item names and picture addresses go in, nothing about
who wore them. The pictures themselves stay on the game's server (web.poecdn.com).

    python easy_pob/make_icons.py
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE.parent / "자체AI" / "data"


def main() -> None:
    out: dict[str, str] = {}
    files = sorted(RAW.glob("*/raw/*.json"))
    for f in files:
        try:
            items = (json.loads(f.read_text(encoding="utf-8")).get("items") or {}).get("items") or []
        except (OSError, ValueError):
            continue
        for it in items:
            icon = it.get("icon")
            if icon:
                if it.get("frameType") in (3, 10) and it.get("name"):
                    out.setdefault("u:" + it["name"].replace("Foulborn ", ""), icon)
                elif it.get("baseType"):
                    out.setdefault("b:" + it["baseType"], icon)
            for gem in it.get("socketedItems") or []:
                name = gem.get("baseType") or gem.get("typeLine")
                if gem.get("icon") and name:
                    out.setdefault("g:" + name.replace(" Support", ""), gem["icon"])
    (HERE / "web" / "icons.json").write_text(json.dumps(out, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    kinds = {k: sum(1 for x in out if x.startswith(k)) for k in ("u:", "b:", "g:")}
    print(f"{len(files)} characters -> {kinds['u:']} uniques, {kinds['b:']} base types, {kinds['g:']} gems")


if __name__ == "__main__":
    main()

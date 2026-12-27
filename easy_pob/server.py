"""Easy PoB: a simple screen over the real Path of Building calculation.

Runs a small web server on this PC only (127.0.0.1) and opens it in the browser.
It has its own hidden PoB engine and its own save folder (easy_pob/builds); the normal
PoB program, its settings and its saved builds are only ever read, never written.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WEB = HERE / "web"
SAVES = HERE / "builds"
sys.path.insert(0, str(ROOT / "bridge"))

# PoB's Lua prints a lot while loading; keep the console readable
_console = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
_devnull = os.open(os.devnull, os.O_WRONLY)
os.dup2(_devnull, 1)


def say(text: str) -> None:
    _console.write(text + "\n")
    _console.flush()


from pob_engine import PobEngine, LuaError  # noqa: E402

LOCK = threading.Lock()
ENGINE: PobEngine | None = None
STATE = {"loaded": False, "file": None, "starting": True, "error": None}

# bridge functions the page may call, by name
ALLOWED = {
    "easy_state", "easy_config", "easy_set_config", "easy_tree", "easy_node", "easy_node_gain", "easy_toggle_node",
    "easy_undo", "easy_classes", "easy_set_level", "easy_set_flask", "easy_find_gems", "easy_find_uniques",
    "equip_item", "unequip", "set_class", "reset_tree", "set_main_skill", "main_skill_options",
    "easy_find_bases", "easy_find_mods", "easy_make_rare",
    "add_group", "remove_group", "set_group", "add_gem", "replace_gem", "remove_gem", "set_gem",
}


def ensure_korean() -> None:
    """The game's official Korean names are built once per PC (the PoB window does the same at its
    first start). Without internet the screen still works, with English names."""
    if (ROOT / "bridge" / "generated" / "ko.lua").exists():
        return
    STATE["note"] = "처음 실행 준비 중입니다. 게임 공식 한글 사전을 만들고 있습니다 (1~2분, 인터넷 필요)."
    try:
        import gen_korean
        gen_korean.main()
    except (Exception, SystemExit) as ex:
        print(f"Korean dictionary is unavailable: {ex}")
    STATE["note"] = None


def start_engine() -> None:
    global ENGINE
    try:
        ensure_korean()
        e = PobEngine()
        e._set_global("EASY_BRIDGE_DIR", (ROOT / "bridge").as_posix())
        e.run((HERE / "easy.lua").read_text(encoding="utf-8"), name="easy.lua")
        if SEARCH.exists():  # own AI: the tree search (the trained model is optional, see advisor())
            e.run(SEARCH.read_text(encoding="utf-8"), name="search.lua")
        e.new()  # an empty build, so the class list is there before anything is opened
        ENGINE = e
    except Exception as ex:  # shown on the page instead of a blank screen
        STATE["error"] = f"{type(ex).__name__}: {ex}"
        traceback.print_exc()
    STATE["starting"] = False


OWN_AI = ROOT / "자체AI"
SEARCH = OWN_AI / "탐색" / "search.lua"
GOALS = {"balance": (1.0, 1.0), "dps": (1.0, 0.3), "tank": (0.3, 1.0)}
_advisor: object = None   # None = not tried yet, False = not available


def advisor():
    """The trained model: the one that came with the program (자체AI/모델/model.json), or a newer one trained on this PC.
    Without it the search still works: it then relies on PoB's numbers alone."""
    global _advisor
    if _advisor is None:
        _advisor = False
        try:
            sys.path.insert(0, str(OWN_AI / "모델"))
            from lite import find
            found, where = find(OWN_AI)
            _advisor = found or False
            if not found:
                say(f"학습한 모델 없이 탐색만 합니다 ({where})")
        except Exception as ex:   # a copy without the model folder
            say(f"학습한 모델 없이 탐색만 합니다 ({type(ex).__name__}: {str(ex)[:120]})")
    return _advisor or None


def locked_start() -> None:
    with LOCK:
        start_engine()


def pob_build_dirs() -> list[Path]:
    home = Path.home()
    cands = [home / "Documents" / "Path of Building" / "Builds",
             home / "OneDrive" / "Documents" / "Path of Building" / "Builds",
             home / "OneDrive" / "문서" / "Path of Building" / "Builds",
             ROOT / "pob" / "src" / "Builds", ROOT / "builds"]
    return [p for p in cands if p.is_dir()]


# Share sites PoB itself supports: page address -> address of the raw build code
SHARE_SITES = [
    (r"pobb\.in/(?:pob/)?([\w-]+)", "https://pobb.in/pob/{}"),
    (r"pastebin\.com/(?:raw/)?(\w+)", "https://pastebin.com/raw/{}"),
    (r"maxroll\.gg/poe/pob/([\w-]+)", "https://maxroll.gg/poe/api/pob/{}"),
    (r"pob\.codes/b/([^?\s/]+)", "https://api.pob.codes/{}/raw"),
    (r"rentry\.co/(\w+)", "https://rentry.co/paste/{}/raw"),
    (r"poedb\.tw/pob/([\w-]+)", "https://poedb.tw/pob/{}/raw"),
]


def fetch_share_code(url: str) -> str:
    import re
    import urllib.request
    for pattern, raw in SHARE_SITES:
        m = re.search(pattern, url)
        if m:
            req = urllib.request.Request(raw.format(m.group(1)), headers={"User-Agent": "Mozilla/5.0 (easy-pob)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace").strip()
    raise RuntimeError("지원하지 않는 주소입니다. pobb.in, pastebin.com, maxroll.gg, pob.codes, rentry.co, poedb.tw 주소나 PoB 코드를 넣어 주세요.")


def load_text(e: PobEngine, text: str) -> None:
    """A build as PoB XML or as a share code. The name is set afterwards (set_name): the engine's
    own loader cannot take a Korean name."""
    text = text.strip()
    if text.startswith("<"):
        e.load_xml(text, "build")
    else:
        e.load_code(text, "build")


def set_name(e: PobEngine, name: str) -> None:
    e._set_global("__easy_name", name)
    e.run("build.buildName = __easy_name")


def clean_name(name: str) -> str:
    return "".join(c for c in (name or "") if c not in '\\/:*?"<>|').strip()[:80]


def api(fn: str, args: list) -> object:
    e = ENGINE
    if e is None:
        raise RuntimeError(STATE["error"] or "계산 엔진을 여는 중입니다. 잠시만 기다려 주세요.")
    if fn == "builds":
        mine = [{"path": str(f), "name": f.stem, "mine": True, "time": f.stat().st_mtime}
                for f in SAVES.glob("*.xml")] if SAVES.is_dir() else []
        pob = [{"path": str(f), "name": f.stem, "mine": False, "time": f.stat().st_mtime}
               for d in pob_build_dirs() for f in d.rglob("*.xml")]
        key = lambda b: -b["time"]
        return {"mine": sorted(mine, key=key), "pob": sorted(pob, key=key)[:200], "classes": e.call("easy_classes")}
    if fn == "open":
        path = Path(args[0]).resolve()
        ok = any(path.is_relative_to(d.resolve()) for d in pob_build_dirs() + [SAVES]) and path.suffix == ".xml"
        if not ok:
            raise RuntimeError("열 수 없는 파일입니다.")
        load_text(e, path.read_text(encoding="utf-8"))
        set_name(e, path.stem)
        STATE.update(loaded=True, file=str(path) if path.is_relative_to(SAVES.resolve()) else None)
        return e.call("easy_state")
    if fn == "new":
        name, cls, asc, level = (list(args) + [None] * 4)[:4]
        e.new()
        r = e.call("setup_new_build", cls, asc, level)
        if isinstance(r, dict) and r.get("error"):
            raise RuntimeError(r["error"])
        set_name(e, clean_name(name) or "새 빌드")
        STATE.update(loaded=True, file=None)
        return e.call("easy_state")
    if fn == "import":
        text = (args[0] or "").strip()
        if text.startswith("http"):
            text = fetch_share_code(text)
        load_text(e, text)
        set_name(e, clean_name(args[1] if len(args) > 1 else "") or "가져온 빌드")
        STATE.update(loaded=True, file=None)
        return e.call("easy_state")
    if not STATE["loaded"]:
        raise RuntimeError("먼저 빌드를 열거나 새로 만드세요.")
    if fn == "save":
        name = clean_name(args[0] if args else "") or e.run("return build.buildName") or "빌드"
        SAVES.mkdir(exist_ok=True)
        path = SAVES / f"{name}.xml"
        set_name(e, name)
        path.write_text(e.export_xml(), encoding="utf-8")
        STATE["file"] = str(path)
        return {"saved": str(path), "name": name}
    if fn == "delete":
        path = Path(args[0]).resolve()
        if not path.is_relative_to(SAVES.resolve()) or path.suffix != ".xml":
            raise RuntimeError("여기서 만든 빌드만 지울 수 있습니다.")
        trash = SAVES / "지운 빌드"
        trash.mkdir(exist_ok=True)
        path.replace(trash / f"{path.stem}_{int(time.time())}.xml")  # moved aside, not destroyed
        return True
    if fn == "ai_info":
        return {"search": SEARCH.exists(), "model": advisor() is not None}
    if fn == "ai_round":
        if not SEARCH.exists():
            raise RuntimeError("자체 AI 폴더(자체AI/탐색)가 없습니다.")
        w = GOALS.get(args[0] if args else "balance", GOALS["balance"])
        a = advisor()
        if a:
            try:
                a.advise(e)
            except Exception as ex:   # a build the model cannot read: search without it
                say(f"모델 조언 실패: {str(ex)[:150]}")
                e.call("easy_ai_advise")
        else:
            e.call("easy_ai_advise")
        r = e.call("easy_ai_round", w[0], w[1])
        if isinstance(r, dict) and r.get("error"):
            raise RuntimeError(r["error"])
        if not r.get("improved") and (OWN_AI / "추천" / "recommend.py").exists():
            # the tree is done: see whether an allocated mastery has a better effect (costs no points)
            sys.path.insert(0, str(OWN_AI / "추천"))
            import recommend
            m = recommend.mastery_round(e, w)
            if m.get("improved"):
                # "new": a mastery the tree did not have, paid for with its least useful point
                gone = (m.get("removed") or [m["removedNode"]]) if m.get("new") else [m["was"]]
                names = e.call("easy_names", [m["mastery"], m["now"]] + gone)
                r = {"improved": True, "mastery": names.get(m["mastery"], m["mastery"]), "newMastery": bool(m.get("new")),
                     "removed": [names.get(x, x) for x in gone], "added": [names.get(m["now"], m["now"])],
                     "points": 1 if m.get("new") else 0, "pobPct": m["pobPct"], "dps": m["dps"], "ehp": m["ehp"]}
        r["model"] = a is not None
        return r
    if fn == "suggest":   # other unique items and support gems, with the price asked now (자체AI/추천)
        if not SEARCH.exists():
            raise RuntimeError("자체 AI 폴더(자체AI/탐색)가 없습니다.")
        sys.path.insert(0, str(OWN_AI / "추천"))
        import recommend
        budget = float(args[1]) if len(args) > 1 and args[1] not in (None, "") else None
        r = recommend.suggest(e, GOALS.get(args[0], GOALS["balance"]), budget, unit=args[2] if len(args) > 2 else "chaos",
                              parts=args[3] if len(args) > 3 else None)
        if r.get("error") and not r.get("options"):
            raise RuntimeError("점수를 낼 수 없습니다. 주 스킬과 장비가 있는지 확인하세요." if r["error"] == "nothing to score" else r["error"])
        names = {x for o in r.get("options", []) for x in (o["name"], o.get("was"), o.get("slot")) if x}
        names |= {x for o in r.get("options", []) for roll in o.get("rolls") or [] for x in (roll["want"], roll["best"])}
        names |= {n["slot"] for n in r.get("rareNotes") or []}
        names |= {x for n in list(r.get("rareNotes") or []) + list(r.get("options") or []) if n.get("hint") for x in (n["hint"]["was"], n["hint"]["now"])}
        fa = r.get("flaskAdvice") or {}
        names |= {x["line"] for x in fa.get("mods") or []} | {x["name"] for x in fa.get("kinds") or []} | ({fa["scope"]} if fa.get("scope") else set())
        r["names"] = e.call("easy_names", sorted(names))
        return r
    if fn == "suggest_apply":   # args: the options as suggest gave them (one, or the steps of a set)
        STATE["before_suggestion"] = (e.export_xml(), e.run("return build.buildName"))
        r = None
        for o in args:
            e._set_global("__easy_a", o.get("slot") or o.get("was") or "")
            e._set_global("__easy_b", o.get("text") or o["name"])
            how = "gem" if o.get("kind") == "gem" else "text" if o.get("text") else "item"
            r = json.loads(e.run(f"return search.apply_{how}(__easy_a, __easy_b)"))
            if r.get("error"):
                raise RuntimeError("바꾸지 못했습니다.")
        return r
    if fn == "suggest_undo":
        if not STATE.get("before_suggestion"):
            raise RuntimeError("되돌릴 것이 없습니다.")
        xml, name = STATE.pop("before_suggestion")
        e.load_xml(xml, "build")
        set_name(e, name)
        return True
    if fn == "price":
        import trade
        r = trade.price(name=args[0], realm="kakao", limit=10, online=False)
        rate = trade.currency_rate("divine", "chaos", realm="kakao").get("rate")
        return {"listed": r.get("totalListings"), "cheapest": r.get("cheapest"), "divine": rate, "url": r.get("url")}
    if fn == "code":
        return {"code": e.export_code()}
    if fn not in ALLOWED:
        raise RuntimeError(f"모르는 요청입니다: {fn}")
    result = e.call(fn, *args)
    if isinstance(result, dict) and result.get("error"):
        raise RuntimeError(result["error"])
    return result


TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".json": "application/json"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet
        pass

    def send(self, code: int, body: bytes, ctype: str, cache: bool = False) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=86400" if cache else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def local_only(self) -> bool:
        # pages of other sites must not be able to drive this server
        # (a page served from another port of this PC is another site too: the origin must be this server)
        full = self.headers.get("Host") or ""
        origin = self.headers.get("Origin")
        ok = full.split(":")[0] in ("127.0.0.1", "localhost") and (not origin or origin.split("//")[-1] == full)
        if not ok:
            self.send(403, b"forbidden", "text/plain")
        return ok

    def do_GET(self):
        if not self.local_only():
            return
        path = self.path.split("?")[0]
        if path == "/api/status":
            body = json.dumps({"ready": ENGINE is not None, "error": STATE["error"], "loaded": STATE["loaded"],
                               "note": STATE.get("note")})
            return self.send(200, body.encode(), "application/json")
        if path.startswith("/treeart/"):
            # node pictures: PoB's own sprite sheets, read from its folder
            parts = path.split("/")
            art = (ROOT / "pob" / "src" / "TreeData" / parts[2] / parts[3]).resolve() if len(parts) == 4 else None
            if art and art.is_relative_to((ROOT / "pob" / "src" / "TreeData").resolve()) and art.is_file():
                return self.send(200, art.read_bytes(), {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(art.suffix, "application/octet-stream"), cache=True)
            return self.send(404, b"not found", "text/plain")
        file = (WEB / (path.lstrip("/") or "index.html")).resolve()
        if not file.is_relative_to(WEB.resolve()) or not file.is_file():
            return self.send(404, b"not found", "text/plain")
        self.send(200, file.read_bytes(), TYPES.get(file.suffix, "application/octet-stream"))

    def do_POST(self):
        if not self.local_only():
            return
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            with LOCK:
                out = {"ok": True, "result": api(req.get("fn", ""), req.get("args") or [])}
                if req.get("state") and STATE["loaded"]:
                    out["state"] = ENGINE.call("easy_state")
        except (RuntimeError, LuaError, OSError) as ex:
            out = {"ok": False, "error": str(ex)[:400]}
        except Exception as ex:
            traceback.print_exc()
            out = {"ok": False, "error": f"{type(ex).__name__}: {str(ex)[:300]}"}
        self.send(200, json.dumps(out, ensure_ascii=False).encode("utf-8"), "application/json")


class Server(ThreadingHTTPServer):
    # on Windows "reuse" would let a second copy open the same port; it must move on to the next one
    allow_reuse_address = False


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()
    server = None
    for port in range(a.port, a.port + 20):
        try:
            server = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    if server is None:
        raise SystemExit("빈 포트를 찾지 못했습니다.")
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    say(f"쉬운 PoB: {url}  (이 창을 닫으면 꺼집니다)")
    # the engine and every call into it live on one thread at a time (LOCK); it starts while the page loads
    threading.Thread(target=locked_start, daemon=True).start()
    if not a.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

"""Price lookups on the official Path of Exile trade sites.

Uses the public search the trade pages themselves use, without logging in:
the Korean realm (poe.kakaogames.com) and the international one are separate
markets. Requests are paced to stay inside the limits the sites announce.
"""
from __future__ import annotations

import json
import re
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REALMS = {
    "kakao": "https://poe.kakaogames.com",
    "global": "https://www.pathofexile.com",
}
AGENT = "Mozilla/5.0 (pob-bridge price check)"
CACHE_DIR = Path(__file__).resolve().parent / "generated"
DATA_TTL = 24 * 3600      # item / stat lists
RESULT_TTL = 10 * 60      # search results
MIN_GAP = 2.5             # seconds between requests until the site has said what it allows
MAX_WAIT = 75             # longer than this and the caller is told to come back later

_last_request = 0.0
_blocked_until = 0.0
# What the site announced with its last answer, per kind of request (search, fetch, exchange):
# {"rules": [(hits, seconds)], "state": [hits so far], "at": time of that answer, "last": time of our last request}
_limits: dict[str, dict] = {}


def _kind(url: str) -> str:
    return url.split("/api/trade/")[1].split("/")[0] if "/api/trade/" in url else "other"


def _learn(kind: str, headers) -> None:
    """Remember the limits the site names, e.g. "X-Rate-Limit-Ip: 5:10:60,15:60:300" (5 per 10 s, 15 per 60 s)
    and how much of each is used ("X-Rate-Limit-Ip-State: 1:10:0,5:60:0")."""
    rules, state = [], []
    for name in (headers.get("X-Rate-Limit-Rules") or "").split(","):
        name = name.strip()
        if not name:
            continue
        r = [x.split(":") for x in (headers.get(f"X-Rate-Limit-{name}") or "").split(",") if x.count(":") == 2]
        u = [x.split(":") for x in (headers.get(f"X-Rate-Limit-{name}-State") or "").split(",") if x.count(":") == 2]
        for i, rule in enumerate(r):
            rules.append((int(rule[0]), int(rule[1])))
            state.append(int(u[i][0]) if i < len(u) else 0)
    if rules:
        _limits[kind] = {"rules": rules, "state": state, "at": time.time(), "last": time.time()}


def _pause(kind: str) -> float:
    """Seconds to wait before the next request of this kind so that no announced limit is reached.
    We stay at 80% of every limit: when a window is that full we wait until it has passed."""
    now = time.time()
    known = _limits.get(kind)
    if not known:
        return max(0.0, _last_request + MIN_GAP - now)
    wait = 0.0
    for (hits, seconds), used in zip(known["rules"], known["state"]):
        if hits <= 0:
            continue
        wait = max(wait, known["last"] + 1.25 * seconds / hits / 4 - now)   # never in a burst
        if used + 1 > 0.8 * hits:
            wait = max(wait, known["at"] + seconds - now)
    return max(0.0, wait)
_memory: dict[str, tuple[float, object]] = {}
NUM = re.compile(r"[+-]?\d+(?:\.\d+)?")


class TradeError(RuntimeError):
    pass


def _request(url: str, body: dict | None = None) -> object:
    global _last_request, _blocked_until
    now = time.time()
    if now < _blocked_until:
        raise TradeError(f"The trade site asked us to wait; try again in {int(_blocked_until - now) + 1}s.")
    kind = _kind(url)
    wait = _pause(kind)
    if wait > MAX_WAIT:
        raise TradeError(f"The trade site allows no more questions for now; wait about {int(wait) + 1}s.")
    if wait > 0:
        time.sleep(wait)
    _last_request = time.time()
    if kind in _limits:
        _limits[kind]["last"] = _last_request
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"User-Agent": AGENT, "Accept": "application/json"}
    if data:
        headers["Content-Type"] = "application/json"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=30) as r:
            _learn(kind, r.headers)
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as ex:
        _learn(kind, ex.headers)
        if ex.code == 429:
            _blocked_until = time.time() + int(ex.headers.get("Retry-After") or 60)
            raise TradeError("The trade site is rate limiting us; wait a minute before the next price check.") from None
        try:
            message = json.loads(ex.read().decode("utf-8", "replace"))["error"]["message"]
        except Exception:
            message = ex.reason
        raise TradeError(f"Trade site answered {ex.code}: {message}") from None
    except urllib.error.URLError as ex:
        raise TradeError(f"Could not reach the trade site: {ex.reason}") from None
    except (OSError, ValueError) as ex:   # a connection cut while reading, or a maintenance page instead of JSON
        raise TradeError(f"The trade site did not give a usable answer: {str(ex)[:80]}") from None


def _data(realm: str, name: str) -> list:
    """Static lists (items, stats, leagues, static), cached on disk for a day."""
    key = f"{realm}_{name}"
    hit = _memory.get(key)
    if hit and time.time() - hit[0] < DATA_TTL:
        return hit[1]
    path = CACHE_DIR / f"trade_{key}.json"
    result = None
    try:
        if time.time() - path.stat().st_mtime < DATA_TTL:
            result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass   # no file yet, or one cut short when the program was closed while writing: ask again
    if result is None:
        result = _request(f"{REALMS[realm]}/api/trade/data/{name}")["result"]
        try:   # written whole or not at all; a folder that cannot be written only costs the next start a question
            CACHE_DIR.mkdir(exist_ok=True)
            part = path.with_suffix(".part")
            part.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            part.replace(path)
        except OSError:
            pass
    _memory[key] = (time.time(), result)
    return result


def _realm(realm: str | None) -> str:
    realm = (realm or "kakao").lower()
    if realm not in REALMS:
        raise TradeError("realm must be 'kakao' (Korean server) or 'global' (international server)")
    return realm


def leagues(realm: str | None = None) -> list[dict]:
    realm = _realm(realm)
    return [{"id": l["id"], "name": l["text"]} for l in _data(realm, "leagues") if l.get("realm", "pc") == "pc"]


def current_league(realm: str) -> str:
    """The challenge league: the first one listed that is not a permanent league."""
    return _data(realm, "leagues")[0]["id"]


def _local_names(realm: str) -> dict[str, dict]:
    """English item name / base type -> the same entry as the realm's site spells it."""
    key = f"names_{realm}"
    hit = _memory.get(key)
    if hit:
        return hit[1]
    names: dict[str, dict] = {}
    english = _data("global", "items")
    if realm == "global":
        for g in english:
            for e in g["entries"]:
                names.setdefault((e.get("name") or e["type"]).lower(), e)
    else:
        from gen_korean import align
        local = {g["id"]: g["entries"] for g in _data(realm, "items")}
        for g in english:
            for a, b in align(g["entries"], local.get(g["id"], [])):
                names.setdefault((a.get("name") or a["type"]).lower(), b)
                if not a.get("name"):
                    names.setdefault(("type:" + a["type"]).lower(), b)
    for k in list(names):  # "Mjolner" finds "Mjölner"
        names.setdefault(_plain(k), names[k])
    _memory[key] = (time.time(), names)
    return names


def english_type(realm: str, local: str) -> str | None:
    """The English base type for a base type as the realm's site spells it ("거인 건틀릿" -> "Titan Gauntlets")."""
    realm = _realm(realm)
    if realm == "global":
        return local
    key = f"types_{realm}"
    hit = _memory.get(key)
    if not hit:
        from gen_korean import align
        back: dict[str, str] = {}
        there = {g["id"]: g["entries"] for g in _data(realm, "items")}
        for g in _data("global", "items"):
            for a, b in align(g["entries"], there.get(g["id"], [])):
                if not a.get("name"):
                    back.setdefault(b["type"], a["type"])
        hit = (time.time(), back)
        _memory[key] = hit
    return hit[1].get(local)


def local_type(realm: str, english: str) -> str | None:
    """The base type as the realm's site spells it ("Diamond Flask" -> "다이아몬드 플라스크"): searches take that spelling."""
    realm = _realm(realm)
    if realm == "global":
        return english
    english_type(realm, "")   # fills the table
    key = f"types_back_{realm}"
    hit = _memory.get(key)
    if not hit:
        hit = (time.time(), {en: local for local, en in _memory[f"types_{realm}"][1].items()})
        _memory[key] = hit
    return hit[1].get(english)


def local_stat(realm: str, stat_id: str) -> str | None:
    """The wording of a filter in the realm's language, with # for the numbers ("생명력 최대치 #% 증가")."""
    realm = _realm(realm)
    key = f"stat_texts_{realm}"
    hit = _memory.get(key)
    if not hit:
        hit = (time.time(), {e["id"]: e["text"] for g in _data(realm, "stats") for e in g["entries"]})
        _memory[key] = hit
    return hit[1].get(stat_id)


def stat_ids(prefix: str, kind: str = "explicit") -> dict[str, str]:
    """Filter ids by their English wording, for the wordings that start with `prefix` ("1 Added Passive Skill is ")."""
    return {e["text"]: e["id"] for g in _data("global", "stats") if g["id"] == kind for e in g["entries"] if e["text"].startswith(prefix)}


def stat_text(stat_id: str) -> str | None:
    """The English wording of a trade filter id ("explicit.stat_3299347043" -> "+# to maximum Life")."""
    hit = _memory.get("stat_texts")
    if not hit:
        hit = (time.time(), {e["id"]: e["text"] for g in _data("global", "stats") for e in g["entries"]})
        _memory["stat_texts"] = hit
    return hit[1].get(stat_id)


def english_line(mod: dict) -> str | None:
    """A modifier of a listing in English, whatever language the site answered in: the wording comes from
    the filter id, the numbers from the line itself ("생명력 최대치 +149" -> "+149 to maximum Life")."""
    text = stat_text((mod.get("hash") or "").removeprefix("stat."))
    if not text or "\n" in text:
        return None
    text = text.replace(" (Local)", "")
    # one filter covers both directions ("#% increased Attribute Requirements" also finds "18% reduced"):
    # the direction is in the listing's own words
    said = mod.get("description") or ""
    for a, b, ko_a, ko_b in (("increased", "reduced", "증가", "감소"), ("more", "less", "증폭", "감폭")):
        down = (ko_b in said or f" {b} " in f" {said} ") and ko_a not in said and f" {a} " not in f" {said} "
        if down and f" {a} " in f" {text} " and f" {b} " not in f" {text} ":
            text = f" {text} ".replace(f" {a} ", f" {b} ", 1).strip()
    if "#" not in text:   # a line without a number to fill in ("1 Added Passive Skill is Feed the Fury")
        return text
    values = [v.lstrip("+") for v in NUM.findall(mod.get("description") or "")]
    if text.count("#") != len(values):
        return None
    for v in values:
        if v.startswith("-"):   # "+#" with a negative value is written "-5"
            text = text.replace("+#", v, 1) if "+#" in text and text.index("+#") <= text.index("#") else text.replace("#", v, 1)
        else:
            text = text.replace("#", v, 1)
    return text


def search(query: dict, sort: dict, realm: str | None = None, league: str | None = None, limit: int = 5) -> dict:
    """A search the caller wrote itself. Returns {"total", "url", "rows": [{"price", "currency", "item"}]} with the
    items as the site sends them. Without logging in the site refuses weighted sums ("query too complex"),
    but takes a few least values together with a highest price."""
    realm = _realm(realm)
    league = league or current_league(realm)
    site, path = REALMS[realm], urllib.parse.quote(league)
    found = _request(f"{site}/api/trade/search/{path}", {"query": query, "sort": sort})
    ids = found.get("result", [])[:max(1, min(limit, 10))]
    rows = []
    if ids:
        for row in _request(f"{site}/api/trade/fetch/{','.join(ids)}?query={found['id']}").get("result", []):
            if row:
                p = (row.get("listing") or {}).get("price") or {}
                rows.append({"price": p.get("amount"), "currency": p.get("currency"), "item": row.get("item") or {}})
    return {"total": found.get("total", 0), "url": f"{site}/trade/search/{path}/{found['id']}", "rows": rows}


def _plain(text: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def find_stats(query: str, limit: int = 15) -> list[dict]:
    """Trade filter ids for a modifier, e.g. '+# to maximum Life'. Ids are the same in every realm."""
    q = NUM.sub("#", query).lower().strip()
    words = [w for w in re.split(r"[^a-z]+", q) if w]
    exact, partial = [], []
    for g in _data("global", "stats"):
        for e in g["entries"]:
            text = e["text"].lower()
            row = {"id": e["id"], "text": e["text"], "kind": g["id"]}
            if text == q or text.replace("+#", "#") == q.replace("+#", "#"):
                exact.append(row)
            elif all(w in text for w in words):
                partial.append(row)
    order = {"pseudo": 0, "explicit": 1, "implicit": 2, "fractured": 3, "crafted": 4, "enchant": 5}
    key = lambda r: (order.get(r["kind"], 9), len(r["text"]))
    return (sorted(exact, key=key) + sorted(partial, key=key))[:limit]


def _stat_id(stat: str) -> str:
    if re.match(r"^[a-z]+\.[\w.|]+$", stat):
        return stat
    hits = find_stats(stat, 1)
    if not hits:
        raise TradeError(f"No trade filter matches the modifier {stat!r}; use find_trade_stats to look one up.")
    return hits[0]["id"]


def _summary(item: dict) -> dict:
    out = {"name": " ".join(x for x in (item.get("name"), item.get("typeLine")) if x), "ilvl": item.get("ilvl")}
    for key in ("implicitMods", "explicitMods", "craftedMods", "fracturedMods", "enchantMods"):
        if item.get(key):
            # newer responses describe each modifier as an object
            out[key] = [m.get("description") if isinstance(m, dict) else m for m in item[key]]
    if item.get("corrupted"):
        out["corrupted"] = True
    sockets = item.get("sockets")
    if sockets:
        groups: dict[int, int] = {}
        for s in sockets:
            groups[s["group"]] = groups.get(s["group"], 0) + 1
        out["sockets"], out["maxLinks"] = len(sockets), max(groups.values())
    return out


def price(name: str | None = None, base: str | None = None, stats: list | None = None, realm: str | None = None,
          league: str | None = None, limit: int = 10, online: bool = True, corrupted: bool | None = None,
          min_links: int | None = None, details: bool = False, foulborn: bool | None = None,
          gem_level: int | None = None) -> dict:
    realm = _realm(realm)
    league = league or current_league(realm)
    names = _local_names(realm)
    query: dict = {"status": {"option": "online" if online else "any"}}
    if name:
        if name.lower().startswith("foulborn "):  # the site files these under the plain name
            name, foulborn = name[9:], True
        entry = names.get(name.lower()) or names.get(_plain(name.lower()))
        if not entry:
            raise TradeError(f"{name!r} is not an item the trade site knows (use the exact English name).")
        if entry.get("name"):
            query["name"] = entry["name"]
        query["type"] = entry["type"]
        if entry.get("disc"):
            query["type"] = {"option": entry["type"], "discriminator": entry["disc"]}
    if base:
        entry = names.get("type:" + base.lower()) or names.get(base.lower())
        if not entry:
            raise TradeError(f"{base!r} is not a base type the trade site knows (use the exact English name).")
        query["type"] = entry["type"]
    if stats:
        filters = []
        for s in stats:
            s = {"stat": s} if isinstance(s, str) else s
            value = {k: s[k] for k in ("min", "max") if s.get(k) is not None}
            filters.append({"id": _stat_id(s["stat"]), "value": value, "disabled": False})
        query["stats"] = [{"type": "and", "filters": filters}]
    misc, sockets = {}, {}
    if corrupted is not None:
        misc["corrupted"] = {"option": "true" if corrupted else "false"}
    if foulborn is not None:
        misc["mutated"] = {"option": "true" if foulborn else "false"}
    if min_links:
        sockets["links"] = {"min": min_links}
    if gem_level:
        misc["gem_level"] = {"min": gem_level}
    if misc or sockets:
        query["filters"] = {}
        if misc:
            query["filters"]["misc_filters"] = {"filters": misc}
        if sockets:
            query["filters"]["socket_filters"] = {"filters": sockets}
    if len(query) == 1:
        raise TradeError("Give at least an item name, a base type or one modifier.")

    cache_key = json.dumps([realm, league, query, limit, details], sort_keys=True)
    hit = _memory.get(cache_key)
    if hit and time.time() - hit[0] < RESULT_TTL:
        return hit[1]

    site = REALMS[realm]
    league_path = urllib.parse.quote(league)
    found = _request(f"{site}/api/trade/search/{league_path}", {"query": query, "sort": {"price": "asc"}})
    ids = found.get("result", [])[:max(1, min(limit, 10))]
    listings = []
    if ids:
        fetched = _request(f"{site}/api/trade/fetch/{','.join(ids)}?query={found['id']}")
        for row in fetched.get("result", []):
            if not row:
                continue
            p = (row.get("listing") or {}).get("price") or {}
            entry = {"price": p.get("amount"), "currency": p.get("currency")}
            if details:
                entry["item"] = _summary(row.get("item") or {})
            listings.append(entry)
    by_currency: dict[str, list[float]] = {}
    for l in listings:
        if l["price"] is not None:
            by_currency.setdefault(l["currency"], []).append(l["price"])
    result = {
        "realm": realm, "league": league, "totalListings": found.get("total", 0),
        "cheapest": listings,
        "typicalPrice": {c: statistics.median(v) for c, v in by_currency.items()},
        "url": f"{site}/trade/search/{league_path}/{found['id']}",
        "note": "Asking prices of the cheapest online listings, not completed sales; the very cheapest are often bait.",
    }
    _memory[cache_key] = (time.time(), result)
    return result


def currency_rate(want: str = "divine", have: str = "chaos", realm: str | None = None, league: str | None = None) -> dict:
    """How much `have` currency sellers ask for one `want` (ids like chaos, divine, exalted, mirror)."""
    realm = _realm(realm)
    league = league or current_league(realm)
    site = REALMS[realm]
    # the rate moves by the hour, not by the minute, and the exchange is the address the site is strictest about:
    # one answer serves every question of the next ten minutes, also those of a program started later
    kept = CACHE_DIR / f"trade_rate_{realm}_{re.sub(r'[^A-Za-z0-9]+', '_', league)}_{want}_{have}.json"
    try:
        if time.time() - kept.stat().st_mtime < RESULT_TTL:
            return json.loads(kept.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    ratios, status = [], "online"
    for status in ("online", "any"):   # a small realm at a quiet hour has nobody online selling: then the offers left standing
        body = {"query": {"status": {"option": status}, "have": [have], "want": [want]}, "sort": {"have": "asc"}, "engine": "new"}
        found = _request(f"{site}/api/trade/exchange/{urllib.parse.quote(league)}", body)
        rows = list((found.get("result") or {}).values())
        recent = []
        for row in rows[:20] if status == "online" else rows:
            listing = row.get("listing") or {}
            for offer in listing.get("offers", []):
                ex, it = offer.get("exchange", {}), offer.get("item", {})
                if ex.get("amount") and it.get("amount"):
                    ratios.append(ex["amount"] / it["amount"])
                    if (listing.get("indexed") or "")[:10] >= time.strftime("%Y-%m-%d", time.gmtime(time.time() - 3 * 86400)):
                        recent.append(ratios[-1])
        if ratios:
            break
    if not ratios:
        return {"realm": realm, "league": league, "error": f"no offers selling {want} for {have}"}
    ratios.sort()
    if status == "online":
        rate = statistics.median(ratios[:10])          # people at their PC now: the cheap end is the going rate
    else:
        # standing offers go back weeks and the cheap end is bait (1 chaos for a divine): the middle of the
        # offers of the last three days, or of all of them when there are too few of those
        rate = statistics.median(recent if len(recent) >= 3 else ratios)
    result = {"realm": realm, "league": league, "want": want, "have": have, "sellers": status,
              "rate": round(rate, 2), "offers": len(ratios),
              "meaning": f"1 {want} costs about this many {have}"}
    try:
        CACHE_DIR.mkdir(exist_ok=True)
        kept.write_text(json.dumps(result), encoding="utf-8")
    except OSError:
        pass
    return result

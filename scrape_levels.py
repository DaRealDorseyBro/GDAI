"""Scrape Geometry Dash levels from the public GD servers.

Two resumable phases:
  python scrape_levels.py search   -> scraped/index.jsonl   (metadata only)
  python scrape_levels.py download -> scraped/levels/<id>/  (level_data.txt + metadata.json)

Level data is saved decoded (plain text), same as "Geometry Dash Level Data 2".
Be polite: default delay is 1.5s between requests.
"""
import argparse
import base64
import itertools
import json
import time
import zlib
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
OUT = HERE / "scraped"
INDEX = OUT / "index.jsonl"
LEVELS = OUT / "levels"

BASE = "https://www.boomlings.com/database/"
SECRET = "Wmfd2893gb7"
COMMON = {"secret": SECRET, "gameVersion": 22, "binaryVersion": 45, "gdw": 0}

# field 43 on demon levels
DEMON_NAMES = {"3": "Easy Demon", "4": "Medium Demon", "0": "Hard Demon",
               "5": "Insane Demon", "6": "Extreme Demon"}
# demonFilter search param -> (label)
DEMON_FILTERS = {1: "Easy Demon", 2: "Medium Demon", 3: "Hard Demon",
                 4: "Insane Demon", 5: "Extreme Demon"}
# search sort types: most liked, featured, awarded, hall of fame, recent, magic
SORT_TYPES = {2: "liked", 17: "featured", 11: "awarded", 16: "hof", 4: "recent", 7: "magic"}

session = requests.Session()
session.headers.update({"User-Agent": ""})  # server rejects browser user agents


def post(endpoint, data, delay, retries=5):
    for attempt in range(retries):
        try:
            r = session.post(BASE + endpoint, data={**COMMON, **data}, timeout=30)
            if r.status_code == 200 and r.text.strip() not in ("", "-1") \
                    and not r.text.lstrip().startswith("<"):
                time.sleep(delay)
                return r.text
            if r.text.strip() == "-1":
                time.sleep(delay)
                return None  # genuinely nothing there
        except requests.RequestException:
            pass
        time.sleep(delay * 2 ** (attempt + 1))
    return None


def kv(raw, sep=":"):
    p = raw.split(sep)
    return dict(zip(p[0::2], p[1::2]))


def parse_search(text):
    parts = text.split("#")
    levels = [kv(x) for x in parts[0].split("|") if x]
    total, offset, size = (int(x) for x in parts[3].split(":"))
    return levels, total, offset, size


def summarize(f):
    desc = ""
    try:
        d = f.get("3", "")
        desc = base64.urlsafe_b64decode(d + "=" * (-len(d) % 4)).decode("utf-8", "replace")
    except Exception:
        pass
    return {
        "level_id": int(f["1"]), "name": f.get("2"), "description": desc,
        "version": f.get("5"), "downloads": int(f.get("10", 0)), "likes": int(f.get("14", 0)),
        "length": f.get("15"), "stars": int(f.get("18", 0)), "featured_score": f.get("19"),
        "epic": f.get("42"), "objects": int(f.get("45", 0)),  # 0 = unknown
        "demon": f.get("17") == "1", "demon_difficulty": DEMON_NAMES.get(f.get("43")),
        "song_id": f.get("35"), "creator_id": f.get("6"),
    }


def cmd_search(a):
    OUT.mkdir(exist_ok=True)
    seen = set()
    if INDEX.exists():
        seen = {json.loads(l)["level_id"] for l in INDEX.open()}
    queries = [{"str": s} for s in a.keywords] or [{"str": ""}]
    combos = itertools.product(DEMON_FILTERS, SORT_TYPES, queries)
    with INDEX.open("a") as out:
        for df, st, q in combos:
            tag = f"{DEMON_FILTERS[df]}/{SORT_TYPES[st]}/{q['str'] or '*'}"
            new = 0
            for page in range(a.pages):
                text = post("getGJLevels21.php", {
                    "type": st, "diff": -2, "demonFilter": df, "len": "-",
                    "page": page, "total": 0, **q}, a.delay)
                if not text:
                    break
                levels, total, offset, size = parse_search(text)
                for f in levels:
                    s = summarize(f)
                    if s["level_id"] in seen:
                        continue
                    seen.add(s["level_id"])
                    s["query"] = tag
                    out.write(json.dumps(s) + "\n")
                    new += 1
                out.flush()
                if offset + size >= total:
                    break
            print(f"{tag}: +{new} (total {len(seen)})")


def cmd_download(a):
    LEVELS.mkdir(parents=True, exist_ok=True)
    rows = [json.loads(l) for l in INDEX.open()]
    rows = [r for r in rows if r["likes"] >= a.min_likes
            and (r["objects"] == 0 or r["objects"] <= a.max_objects)]
    rows.sort(key=lambda r: -r["likes"])
    print(f"{len(rows)} candidates")
    for i, r in enumerate(rows):
        d = LEVELS / str(r["level_id"])
        if (d / "level_data.txt").exists():
            continue
        text = post("downloadGJLevel22.php", {"levelID": r["level_id"]}, a.delay)
        if not text:
            print(f"[{i}] {r['level_id']} failed")
            continue
        f = kv(text.split("#")[0])
        blob = f.get("4", "")
        try:
            data = zlib.decompress(base64.urlsafe_b64decode(blob + "=" * (-len(blob) % 4)), 47)
            data = data.decode("latin1")
        except Exception as e:
            print(f"[{i}] {r['level_id']} decode error: {e}")
            continue
        n = data.count(";") - 1
        if n > a.max_objects:
            print(f"[{i}] {r['name']} skipped ({n} objects)")
            continue
        d.mkdir(exist_ok=True)
        (d / "level_data.txt").write_text(data, encoding="latin1")
        (d / "metadata.json").write_text(json.dumps({**r, "object_records": n}, indent=2))
        print(f"[{i}] {r['name']} [{r['level_id']}] {n} objects")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("--pages", type=int, default=20, help="pages per query (10 levels each)")
    s.add_argument("--keywords", nargs="*", default=[], help="e.g. hell fire inferno")
    s.add_argument("--delay", type=float, default=1.5)
    s.set_defaults(fn=cmd_search)
    d = sub.add_parser("download")
    d.add_argument("--min-likes", type=int, default=500)
    d.add_argument("--max-objects", type=int, default=30000)
    d.add_argument("--delay", type=float, default=1.5)
    d.set_defaults(fn=cmd_download)
    a = p.parse_args()
    a.fn(a)

"""Extract theme/style features from decoded GD level strings.

Usage:
  python extract_features.py [ROOT ...] [--out features]
Defaults to both "Geometry Dash Level Data 2" and "scraped/levels".
Finds every level_data.txt under each ROOT and writes:
  features/features.jsonl   one row per level: palette, header ids, gamemodes, triggers, ...
  features/id_hist.json     {level_id: {object_id: count}}  (for TF-IDF / clustering)
Stdlib only.
"""
import argparse
import base64
import colorsys
import json
import math
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent

# --- object ID tables (well-known 2.1/2.2 IDs) -------------------------------
GAMEMODE_PORTALS = {12: "cube", 13: "ship", 47: "ball", 111: "ufo", 660: "wave",
                    745: "robot", 1331: "spider", 1933: "swing"}
SPEED_PORTALS = {200: 0.5, 201: 1.0, 202: 2.0, 203: 3.0, 1334: 4.0}
SPEED_UPS = {0.5: 251.16, 1.0: 311.58, 2.0: 387.42, 3.0: 468.0, 4.0: 576.0}  # units/sec
OTHER_PORTALS = {10: "gravity_down", 11: "gravity_up", 45: "mirror_on", 46: "mirror_off",
                 99: "size_big", 101: "size_mini", 286: "dual_on", 287: "dual_off",
                 747: "teleport", 749: "teleport_exit"}
TRIGGERS = {899: "color", 901: "move", 1006: "pulse", 1007: "alpha", 1049: "toggle",
            1268: "spawn", 1346: "rotate", 1347: "follow", 1520: "shake", 1585: "animate",
            1595: "touch", 1611: "count", 1612: "instant_count", 1616: "stop",
            1812: "on_death", 2067: "scale", 1913: "camera_offset", 2062: "camera_edge",
            1912: "random", 3033: "keyframe", 1914: "static_camera"}
TEXT_ID = 914

# GD color channel IDs
CH_BG, CH_GROUND, CH_LINE, CH_3DL, CH_OBJ = 1000, 1001, 1002, 1003, 1004
CH_G2 = 1009
HUE_BUCKETS = ["red", "orange", "yellow", "lime", "green", "teal", "cyan", "azure",
               "blue", "purple", "magenta", "pink"]


def kv_pairs(s, sep):
    p = s.split(sep)
    return dict(zip(p[0::2], p[1::2]))


def rgb_name(r, g, b):
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    if v < 0.22:
        return "black"
    if s < 0.18:
        return "white" if v > 0.8 else "gray"
    return ("dark " if v < 0.5 else "") + HUE_BUCKETS[int(((h * 360 + 15) % 360) // 30)]


def hue_bucket(r, g, b):
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    if v < 0.22 or s < 0.18:
        return None
    return HUE_BUCKETS[int(((h * 360 + 15) % 360) // 30)]


def parse_channels(raw):
    """kS38 value -> {channel_id: (r, g, b)} with copy-channel inheritance resolved."""
    chans = {}
    for c in raw.split("|"):
        if not c:
            continue
        d = kv_pairs(c, "_")
        try:
            cid = int(d["6"])
        except (KeyError, ValueError):
            continue
        chans[cid] = {"rgb": (int(d.get("1", 0)), int(d.get("2", 0)), int(d.get("3", 0))),
                      "player": int(d.get("4", -1)), "copy": int(d.get("9", 0) or 0)}
    out = {}
    for cid, c in chans.items():
        seen = set()
        while c["copy"] and c["copy"] in chans and c["copy"] not in seen:
            seen.add(c["copy"])
            c = chans[c["copy"]]
        out[cid] = {"rgb": c["rgb"], "player": c["player"]}
    return out


def parse_header(h):
    parts = h.split(",")
    d = dict(zip(parts[0::2], parts[1::2]))
    return d


def level_duration(speed_changes, start_speed, max_x):
    """Approximate seconds from x=0 to max_x given speed portals sorted by x."""
    t, x, spd = 0.0, 0.0, start_speed
    for px, ns in sorted(speed_changes):
        px = min(px, max_x)
        if px > x:
            t += (px - x) / SPEED_UPS[spd]
            x = px
        spd = ns
    if max_x > x:
        t += (max_x - x) / SPEED_UPS[spd]
    return t


def extract(path):
    raw = Path(path).read_text(encoding="latin1")
    segs = raw.split(";")
    header = parse_header(segs[0])
    chans = parse_channels(header.get("kS38", ""))
    start_speed = {"0": 0.5, "1": 1.0, "2": 2.0, "3": 3.0, "4": 4.0}.get(header.get("kA4", "1"), 1.0)

    ids = Counter()
    xs = []
    portals = Counter()
    gm_events, speed_events = [], []
    trig = Counter()
    trig_hues = Counter()
    groups, texts = set(), []
    n = 0
    for rec in segs[1:]:
        if not rec:
            continue
        p = rec.split(",")
        if len(p) < 4:
            continue
        d = dict(zip(p[0::2], p[1::2]))
        try:
            oid = int(d["1"])
            x = float(d.get("2", 0))
        except (KeyError, ValueError):
            continue
        n += 1
        ids[oid] += 1
        xs.append(x)
        g = d.get("57")
        if g:
            groups.update(g.split("."))
        if oid in GAMEMODE_PORTALS:
            gm_events.append((x, GAMEMODE_PORTALS[oid]))
        elif oid in SPEED_PORTALS:
            speed_events.append((x, SPEED_PORTALS[oid]))
        elif oid in OTHER_PORTALS:
            portals[OTHER_PORTALS[oid]] += 1
        elif oid in TRIGGERS:
            trig[TRIGGERS[oid]] += 1
            if oid == 899 and all(k in d for k in ("7", "8", "9")):
                try:
                    b = hue_bucket(int(d["7"]), int(d["8"]), int(d["9"]))
                except ValueError:
                    b = None
                if b:
                    trig_hues[b] += 1
        elif oid == TEXT_ID and "31" in d:
            try:
                t = base64.urlsafe_b64decode(d["31"] + "=" * (-len(d["31"]) % 4)).decode("utf-8", "ignore")
                texts.append(t.strip()[:80])
            except Exception:
                pass

    max_x = max(xs) if xs else 0.0
    gm_events.sort()
    start_mode = {"0": "cube", "1": "ship", "2": "ball", "3": "ufo", "4": "wave",
                  "5": "robot", "6": "spider", "7": "swing"}.get(header.get("kA2", "0"), "cube")
    # fraction of level length spent in each gamemode (by x)
    gm_frac = Counter()
    cur, last = start_mode, 0.0
    for x, m in gm_events + [(max_x, None)]:
        gm_frac[cur] += max(0.0, x - last)
        last = x
        cur = m or cur
    tot = sum(gm_frac.values()) or 1.0
    gm_frac = {k: round(v / tot, 3) for k, v in gm_frac.items() if v / tot >= 0.005}

    def chan_color(cid):
        c = chans.get(cid)
        return None if not c else {"rgb": list(c["rgb"]), "name": rgb_name(*c["rgb"]),
                                    "player_color": c["player"] != -1}

    # hue histogram over all header channels, weighted by nothing (static palette)
    hdr_hues = Counter(b for c in chans.values() if (b := hue_bucket(*c["rgb"])))
    duration = level_duration(speed_events, start_speed, max_x)
    total_trig = sum(trig.values())

    return {
        "n_objects": n,
        "length_units": round(max_x),
        "duration_s": round(duration, 1),
        "objects_per_sec": round(n / duration, 1) if duration else None,
        "header": {k: header.get(k) for k in ("kA2", "kA3", "kA4", "kA6", "kA7", "kA17", "kA18", "kA13")},
        "bg_id": header.get("kA6"), "ground_id": header.get("kA7"), "start_gamemode": start_mode,
        "palette": {"bg": chan_color(CH_BG), "ground": chan_color(CH_GROUND),
                    "line": chan_color(CH_LINE), "obj": chan_color(CH_OBJ),
                    "3dl": chan_color(CH_3DL), "ground2": chan_color(CH_G2)},
        "header_hues": dict(hdr_hues.most_common()),
        "color_trigger_hues": dict(trig_hues.most_common()),
        "gamemode_fraction": gm_frac,
        "gamemode_portals": sum(1 for _ in gm_events),
        "speed_changes": len(speed_events),
        "portals": dict(portals),
        "triggers": dict(trig.most_common()),
        "trigger_ratio": round(total_trig / n, 3) if n else 0,
        "unique_object_ids": len(ids),
        "unique_groups": len(groups),
        "text_samples": texts[:10],
    }, {str(k): v for k, v in ids.items()}


def level_info(path, root):
    """Name / id / labels from metadata.json (if present) and folder layout."""
    p = Path(path)
    info = {"path": str(p.relative_to(HERE)) if p.is_relative_to(HERE) else str(p)}
    rel = p.relative_to(root).parts
    if len(rel) == 4:  # <theme>/<difficulty>/<level>/level_data.txt (hand-picked set)
        info["folder_theme"], info["folder_difficulty"] = rel[0], rel[1]
    meta = p.parent / "metadata.json"
    if meta.exists():
        m = json.loads(meta.read_text())
        info["level_id"] = m.get("level_id")
        info["name"] = m.get("level_name") or m.get("name")
        info["creator"] = m.get("creator")
        info["difficulty"] = m.get("current_difficulty") or m.get("demon_difficulty")
        info["likes"] = (m.get("server_fields") or {}).get("14", m.get("likes"))
        info["description"] = m.get("description")
        info["query"] = m.get("query")
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("roots", nargs="*")
    ap.add_argument("--out", default=str(HERE / "features"))
    a = ap.parse_args()
    roots = [Path(r).resolve() for r in a.roots] or [
        r for r in (HERE / "Geometry Dash Level Data 2", HERE / "scraped" / "levels") if r.exists()]
    out = Path(a.out)
    out.mkdir(exist_ok=True)
    rows, hists = [], {}
    for root in roots:
        for f in sorted(root.rglob("level_data.txt")):
            info = level_info(f, root)
            feats, hist = extract(f)
            row = {**info, **feats}
            rows.append(row)
            hists[str(info.get("level_id") or info["path"])] = hist
            pal = feats["palette"]
            print(f"{(info.get('name') or f.parent.name)[:28]:28} "
                  f"{info.get('folder_theme', '-'):13} {info.get('folder_difficulty', '-'):13} "
                  f"bg={pal['bg']['name'] if pal['bg'] else '?':10} "
                  f"obj={pal['obj']['name'] if pal['obj'] else '?':10} "
                  f"n={feats['n_objects']:>6} {feats['duration_s']:>5}s "
                  f"modes={','.join(feats['gamemode_fraction'])}")
    with (out / "features.jsonl").open("w") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    (out / "id_hist.json").write_text(json.dumps(hists))
    print(f"\n{len(rows)} levels -> {out}")


if __name__ == "__main__":
    main()

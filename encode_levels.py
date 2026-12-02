"""Encode GD levels as compact text, cut them into training chunks, and decode back.

Encoding (one object per line, objects sorted by x):
    <id> <dx> <y> [<key>=<value> ...]
  dx = x minus the previous object's x (always >= 0). x/y are rounded to integers.
  Editor-only keys (DROP_KEYS) are removed. Everything else is kept verbatim.

Each training sample = one chunk of ~N objects:
    prompt     = level header line + section line + last K objects of the previous chunk
    completion = the chunk's objects + <end_chunk> (or <end_level> for the last chunk)
  The first dx of a chunk is relative to the last object of the previous chunk, so
  generation can run chunk after chunk, feeding the tail back in as context.

Usage:
  python encode_levels.py [ROOT ...] [--out dataset] [--chunk-objects 128] [--context 24]
                          [--max-chunks-per-level 200] [--val-frac 0.1] [--selftest]
Default ROOTs: "Geometry Dash Level Data 2" and scraped/levels (whichever exist).
Writes dataset/train.jsonl, dataset/val.jsonl (split by LEVEL, never by chunk) and stats.json.

As a library:
    encode_level(level_string)        -> list of objects
    make_samples(objs, meta, ...)     -> list of {prompt, completion, ...}
    decode_chunks(chunk_texts, meta)  -> (level_string, n_bad_lines)
"""
import argparse
import hashlib
import json
from pathlib import Path

from extract_features import SPEED_PORTALS, level_duration, parse_header
from level_settings import SPEEDS, encode_prompt_palette, initial_settings

HERE = Path(__file__).resolve().parent

# Editor-only keys: editor layers, editor-disable. Everything else is kept.
DROP_KEYS = {"20", "61", "102"}
MODES = ["cube", "ship", "ball", "ufo", "wave", "robot", "spider", "swing"]
END_CHUNK, END_LEVEL = "<end_chunk>", "<end_level>"
SEP = " | "


# --- parsing ----------------------------------------------------------------
def parse_objects(level_string):
    """-> (header_string, [(x, y, id, [(k, v), ...]), ...]) with x/y rounded to ints."""
    segs = level_string.split(";")
    objs = []
    for rec in segs[1:]:
        p = rec.split(",")
        if len(p) < 6 or len(p) % 2:
            continue
        d = {}
        props = []
        for k, v in zip(p[0::2], p[1::2]):
            if k in d:
                continue
            d[k] = v
            if k not in ("1", "2", "3") and k not in DROP_KEYS:
                props.append((k, v))
        try:
            oid, x, y = int(d["1"]), round(float(d["2"])), round(float(d["3"]))
        except (KeyError, ValueError, OverflowError):
            continue
        if any(" " in v or "=" in v or "\n" in v for _, v in props):
            continue  # can't be represented in the line format
        objs.append((x, y, oid, props))
    objs.sort(key=lambda o: o[0])  # stable: keeps original order within one x
    return segs[0], objs


def fmt_obj(o, prev_x):
    x, y, oid, props = o
    s = f"{oid} {x - prev_x} {y}"
    return s + "".join(f" {k}={v}" for k, v in props) if props else s


def parse_line(line, prev_x):
    p = line.split(" ")
    if len(p) < 3:
        raise ValueError(line)
    oid, dx, y = int(p[0]), int(p[1]), int(p[2])
    props = []  # dx may be negative only for a level's first object (levels can start at x < 0)
    for t in p[3:]:
        k, v = t.split("=", 1)
        props.append((k, v))
    return (prev_x + dx, y, oid, props)


# --- meta / header ------------------------------------------------------------
def hexcol(rgb):
    return "%02x%02x%02x" % tuple(rgb)


def build_meta(header_string, objs, labels=None):
    """Level-level conditioning info, derived from the level itself plus optional labels."""
    h = parse_header(header_string)
    settings = initial_settings(h)
    changes = [(o[0], SPEED_PORTALS[o[2]]) for o in objs if o[2] in SPEED_PORTALS]
    max_x = objs[-1][0] if objs else 0
    meta = dict(labels or {})
    meta.update({
        "mode": MODES[int(h.get("kA2", "0"))] if h.get("kA2", "0").isdigit() and int(h.get("kA2", "0")) < 8 else "cube",
        **settings,
        "dur": round(level_duration(changes, settings["speed"], max_x)), "objs": len(objs),
    })
    return meta


def meta_line(meta):
    return "<level> " + SEP.join(f"{k}={v}" for k, v in meta.items())


def parse_meta_line(line):
    body = line.removeprefix("<level>").strip()
    out = {}
    for part in body.split(SEP):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def build_header(meta):
    """Minimal level header for a generated level (initial colors for the main channels)."""
    chans = encode_prompt_palette(meta)
    speed = str(meta.get("speed_id", ""))
    if speed not in SPEEDS:
        speed = {v: k for k, v in SPEEDS.items()}.get(float(meta.get("speed", 1.0)), "0")
    mode = str(MODES.index(meta["mode"])) if meta.get("mode") in MODES else "0"
    return (f"kS38,{chans},kA13,0,kA15,0,kA16,0,kA14,,kA6,{meta.get('bg', 1)},"
            f"kA7,{meta.get('ground', 1)},kA17,{meta.get('line', 0)},kA18,0,kS39,0,kA2,{mode},"
            f"kA3,0,kA8,0,kA4,{speed},kA9,0,kA10,0,kA11,0")


# --- chunking -------------------------------------------------------------------
def chunk_bounds(objs, n, hard=None, max_chars=None):
    """Cut into chunks.

    Default: ~n objects per chunk, never splitting a column of equal-x objects (up to `hard`).
    With max_chars: cut so each chunk's encoded text stays within that many characters
    (objects vary a lot in length, so this bounds the token count; ~0.9 tokens/char with Qwen).
    A column of equal-x objects may then be split, which is harmless because dx=0 continues it.
    """
    if max_chars:
        out, i, prev_x = [], 0, 0
        while i < len(objs):
            j, used = i, 0
            while j < len(objs):
                size = len(fmt_obj(objs[j], objs[j - 1][0] if j else 0)) + 1
                if j > i and used + size > max_chars:
                    break
                used += size
                j += 1
            out.append((i, j))
            i = j
        return out
    hard = hard or 2 * n
    out, i = [], 0
    while i < len(objs):
        j = min(i + n, len(objs))
        while j < len(objs) and objs[j][0] == objs[j - 1][0] and j - i < hard:
            j += 1
        out.append((i, j))
        i = j
    return out


def encode_lines(objs, prev_x):
    lines = []
    for o in objs:
        lines.append(fmt_obj(o, prev_x))
        prev_x = o[0]
    return lines


def context_start(objs, a, context, context_chars=None):
    """Index of the first context object for a chunk starting at a (<= `context` objects, and
    <= context_chars characters of encoded text when given)."""
    s = max(0, a - context)
    if context_chars:
        used = 0
        for k in range(a - 1, s - 1, -1):
            used += len(fmt_obj(objs[k], objs[k - 1][0] if k else 0)) + 1
            if used > context_chars:
                return k + 1
    return s


def make_samples(objs, meta, chunk_objects=128, context=24, max_chunks=0, max_chunk_chars=None,
                 context_chars=None):
    bounds = chunk_bounds(objs, chunk_objects, max_chars=max_chunk_chars)
    n = len(bounds)
    pick = range(n)
    if max_chunks and n > max_chunks:  # evenly spaced subset; context still comes from the true predecessor
        pick = sorted({round(i * (n - 1) / (max_chunks - 1)) for i in range(max_chunks)})
    head = meta_line(meta)
    samples = []
    for ci in pick:
        a, b = bounds[ci]
        prev_x = objs[a - 1][0] if a else 0
        ctx = objs[context_start(objs, a, context, context_chars):a]
        ctx_lines = encode_lines(ctx, ctx[0][0] if ctx else 0)
        prompt = "\n".join([head, f"<section> {ci + 1}/{n} x={objs[a][0]}", "<context>", *ctx_lines, "<generate>"])
        end = END_LEVEL if ci == n - 1 else END_CHUNK
        completion = "\n".join([*encode_lines(objs[a:b], prev_x), end])
        samples.append({"chunk": ci + 1, "n_chunks": n, "n_objects": b - a,
                        "prompt": prompt, "completion": completion})
    return samples


# --- decoding ---------------------------------------------------------------------
def decode_chunks(chunk_texts, meta, header=None):
    """Chunk completions (in order) -> (level_string, n_bad_lines). Bad lines are skipped."""
    objs, bad, x = [], 0, 0
    for text in chunk_texts:
        for line in text.split("\n"):
            line = line.strip()
            if not line:
                continue
            if line in (END_CHUNK, END_LEVEL):
                break
            try:
                o = parse_line(line, x)
            except (ValueError, IndexError):
                bad += 1
                continue
            objs.append(o)
            x = o[0]
    recs = []
    for x, y, oid, props in objs:
        recs.append(",".join(["1", str(oid), "2", str(x), "3", str(y)] + [t for k, v in props for t in (k, v)]))
    return (header or build_header(meta)) + ";" + ";".join(recs) + ";", bad


# --- dataset ----------------------------------------------------------------------
def find_levels(roots):
    for root in roots:
        for f in sorted(root.rglob("level_data.txt")):
            meta_f = f.parent / "metadata.json"
            m = json.loads(meta_f.read_text()) if meta_f.exists() else {}
            rel = f.relative_to(root).parts
            labels = {}
            theme = rel[0] if len(rel) == 4 else None  # hand-picked set: <theme>/<difficulty>/<level>/
            if theme:
                labels["theme"] = theme
            diff = m.get("current_difficulty") or m.get("demon_difficulty") or (rel[1] if len(rel) == 4 else None)
            if diff:
                labels["diff"] = diff
            yield f, m.get("level_id") or f.parent.name, m.get("level_name") or m.get("name") or f.parent.name, labels


def is_val(level_id, frac):
    return int(hashlib.md5(str(level_id).encode()).hexdigest(), 16) % 10000 < frac * 10000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("roots", nargs="*")
    ap.add_argument("--out", default=str(HERE / "dataset"))
    ap.add_argument("--chunk-objects", type=int, default=128)
    ap.add_argument("--context", type=int, default=24)
    ap.add_argument("--max-chunk-chars", type=int, default=0, help="cut chunks by encoded size instead of object count")
    ap.add_argument("--context-chars", type=int, default=0, help="cap context text at this many characters")
    ap.add_argument("--max-chunks-per-level", type=int, default=200, help="0 = no cap")
    ap.add_argument("--val-frac", type=float, default=0.1)
    ap.add_argument("--selftest", action="store_true", help="verify encode->decode round-trips on every level")
    a = ap.parse_args()

    roots = [Path(r).resolve() for r in a.roots] or [
        r for r in (HERE / "Geometry Dash Level Data 2", HERE / "scraped" / "levels") if r.exists()]
    out = Path(a.out)
    out.mkdir(exist_ok=True)
    files = {"train": (out / "train.jsonl").open("w"), "val": (out / "val.jsonl").open("w")}
    st = {"levels": {"train": 0, "val": 0}, "chunks": {"train": 0, "val": 0}, "chars": 0, "objects": 0}
    failures = 0
    for path, lid, name, labels in find_levels(roots):
        raw = path.read_text(encoding="latin1")
        header, objs = parse_objects(raw)
        if not objs:
            continue
        meta = build_meta(header, objs, labels)
        samples = make_samples(objs, meta, a.chunk_objects, a.context, a.max_chunks_per_level,
                               a.max_chunk_chars or None, a.context_chars or None)

        if a.selftest:
            # full-level round-trip: all chunks (uncapped) decode back to the same objects
            full = make_samples(objs, meta, a.chunk_objects, a.context, 0, a.max_chunk_chars or None,
                                a.context_chars or None)
            lvl, bad = decode_chunks([s["completion"] for s in full], meta, header)
            _, back = parse_objects(lvl)
            if bad or back != objs:
                failures += 1
                print(f"ROUNDTRIP FAIL {name}: bad_lines={bad} objs {len(objs)} -> {len(back)}")

        split = "val" if is_val(lid, a.val_frac) else "train"
        st["levels"][split] += 1
        for s in samples:
            row = {"level_id": lid, "level_name": name, "split": split, **s}
            files[split].write(json.dumps(row) + "\n")
            st["chunks"][split] += 1
            st["chars"] += len(s["prompt"]) + len(s["completion"])
            st["objects"] += s["n_objects"]
    for f in files.values():
        f.close()

    n = sum(st["chunks"].values()) or 1
    st["avg_chars_per_sample"] = round(st["chars"] / n)
    st["est_tokens_per_sample"] = round(st["chars"] / n / 3)  # rough: ~3 chars/token
    st["avg_chars_per_object"] = round(st["chars"] / max(st["objects"], 1), 1)
    (out / "stats.json").write_text(json.dumps(st, indent=2))
    print(json.dumps(st, indent=2))
    if a.selftest:
        print("selftest:", "ALL ROUND-TRIPS OK" if not failures else f"{failures} FAILURES")


if __name__ == "__main__":
    main()

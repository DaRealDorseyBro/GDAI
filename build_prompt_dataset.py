"""Build GDAI prompt/completion rows from the classic Demon design briefs."""
import argparse
from collections import Counter
from contextlib import ExitStack
import gzip
import hashlib
import json
from pathlib import Path

from encode_levels import build_meta, chunk_bounds, make_samples, parse_line, parse_objects
from extract_features import parse_header
from level_settings import palette_header

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "dataset" / "prompted"


def load_target(record):
    path = ROOT / record["target_path"]
    data = path.read_bytes()
    if path.suffix == ".gz":
        data = gzip.decompress(data)
    if hashlib.sha256(data).hexdigest() != record["sha256"]:
        raise ValueError(f"Target digest mismatch for {record['level_id']}")
    return data.decode("latin1")


def write_briefs(records, out):
    lines = ["# Classic Demon design briefs", "",
             "Each brief is paired with the complete level by online ID. The settings below each brief "
             "come from the level's starting header. [Machine-readable catalog](levels.jsonl)", ""]
    for tier in ("Easy Demon", "Medium Demon", "Hard Demon", "Insane Demon", "Extreme Demon"):
        group = sorted((r for r in records if r["difficulty"] == tier),
                       key=lambda r: r["level_name"].casefold())
        lines.extend([f"## {tier} ({len(group)})", ""])
        for r in group:
            s = r["initial_settings"]
            values = [f"Ground ID `{s['ground']}`", f"Ground line ID `{s['line']}`",
                      f"Background ID `{s['bg']}`", f"Starting speed `{s['speed']:g}x` (ID `{s['speed_id']}`)"]
            for label, key in (("Background", "bgcol"), ("Ground", "groundcol")):
                if key in s:
                    color = s[key]
                    values.append(f"{label} `{color if ':' in color else '#' + color}`")
            lines.extend([f"**{r['level_name']}** · {r['publisher']} · {r['theme']} · {r['level_id']}", "",
                          f"{r['prompt']} [Level]({r['level_url']}) · [Gameplay image]({r['evidence']['visual_reference_url']})",
                          "", " · ".join(values), ""])
    temp = out / "PROMPTS.md.tmp"
    temp.write_text("\n".join(lines), encoding="utf8", newline="\n")
    temp.replace(out / "PROMPTS.md")


def build(cap, out, chunk_chars, context_chars, context_objects):
    records = [json.loads(line) for line in (DATA / "levels.jsonl").read_text(encoding="utf8").splitlines()]
    if len(records) != len({r["level_id"] for r in records}) or len(records) != len({r["sha256"] for r in records}):
        raise ValueError("Duplicate level ID or target")
    group_splits = {}
    out.mkdir(parents=True, exist_ok=True)
    counts, chunks, tiers = Counter(), Counter(), Counter()
    encoded = sampled = available = 0
    with ExitStack() as stack:
        handles = {split: stack.enter_context(gzip.open(out / f"{split}.jsonl.gz.tmp", "wt", encoding="utf8", newline="\n", compresslevel=3)) for split in ("train", "val")}
        for r in records:
            lid, split = r["level_id"], r["split"]
            if group_splits.setdefault(r["split_group"], split) != split:
                raise ValueError(f"Related levels cross the split at {lid}")
            if r["game_type"] != "classic" or not r["difficulty"].endswith(" Demon") or r["server_length_code"] not in range(5):
                raise ValueError(f"Expected a classic Demon, got {lid}")
            raw = load_target(r)
            header, objects = parse_objects(raw)
            source_header = parse_header(header)
            if not objects or source_header.get("kA22", "0") not in {"0", "", "false"}:
                raise ValueError(f"Invalid classic level {lid}")
            # The design brief stays in the same <level> header the repo already uses.
            # Keep reference IDs, names, publishers and URLs out of the model input.
            level_meta = build_meta(header, objects)
            r["initial_settings"] = {k: v for k, v in level_meta.items() if k not in ("dur", "objs")}
            r["palette_header"] = palette_header(source_header)
            # dur/objs are left out of the prompt: a user writing a brief can't supply them, and the
            # <section n/N> line already carries the length the generator is asked to produce.
            meta = {"brief": r["prompt"], "theme": r["theme"], "diff": r["difficulty"],
                    "game_type": "classic", **r["initial_settings"]}
            samples = make_samples(objects, meta, max_chunks=cap, context=context_objects,
                                   max_chunk_chars=chunk_chars, context_chars=context_chars)
            if samples[0]["chunk"] != 1 or samples[-1]["chunk"] != samples[-1]["n_chunks"]:
                raise ValueError(f"Missing boundary samples in {lid}")
            bounds = chunk_bounds(objects, 128, max_chars=chunk_chars)
            for sample in samples:
                start, end = bounds[sample["chunk"] - 1]
                x = objects[start - 1][0] if start else 0
                lines = sample["completion"].splitlines()
                stop = "<end_level>" if end == len(objects) else "<end_chunk>"
                if len(lines) != end - start + 1 or lines[-1] != stop:
                    raise ValueError(f"Bad completion length or terminator in {lid}")
                for pos, line in enumerate(lines[:-1], start):
                    restored = parse_line(line, x)
                    if restored != objects[pos]:
                        raise ValueError(f"Object mismatch in {lid}, index {pos}")
                    x = restored[0]
                entry = {"level_id": lid, "level_name": r["level_name"], "split": split, **sample}
                handles[split].write(json.dumps(entry, ensure_ascii=True, separators=(",", ":")) + "\n")
                sampled += sample["n_objects"]
            counts[split] += 1
            chunks[split] += len(samples)
            tiers[r["difficulty"]] += 1
            encoded += len(objects)
            available += len(bounds)
            del objects, raw, samples
    catalog_tmp = out / "levels.jsonl.tmp"
    with catalog_tmp.open("w", encoding="utf8", newline="\n") as catalog:
        for record in records:
            catalog.write(json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n")
    for split in handles:
        (out / f"{split}.jsonl.gz.tmp").replace(out / f"{split}.jsonl.gz")
    catalog_tmp.replace(out / "levels.jsonl")
    write_briefs(records, out)
    stats = {"levels": dict(counts), "chunks": dict(chunks), "difficulty": dict(tiers),
             "source_object_records": sum(r["object_records"] for r in records),
             "objects_representable_by_repo_encoder": encoded,
             "objects_in_completions_verified": sampled, "available_chunks": available,
             "max_chunks_per_level": cap, "max_chunk_chars": chunk_chars, "context_chars": context_chars,
             "max_context_objects": context_objects,
             "unique_full_targets_sha256": len({r["sha256"] for r in records})}
    (out / "stats.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf8")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--max-chunks-per-level", type=int, default=200, help="0 includes every chunk; default matches encode_levels.py")
    p.add_argument("--out", type=Path, default=DATA)
    p.add_argument("--chunk-chars", type=int, default=2200,
                   help="max encoded characters per chunk; 2200 chars + 600 context keeps samples under ~3.1k Qwen tokens")
    p.add_argument("--context-chars", type=int, default=600)
    p.add_argument("--context-objects", type=int, default=64, help="upper bound on context objects")
    args = p.parse_args()
    if args.max_chunks_per_level == 1 or args.max_chunks_per_level < 0:
        p.error("Choose 0 or at least 2 chunks per level")
    build(args.max_chunks_per_level, args.out, args.chunk_chars, args.context_chars, args.context_objects)

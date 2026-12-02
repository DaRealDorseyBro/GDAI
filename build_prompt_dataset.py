"""Build GDAI prompt/completion rows from the classic Demon design briefs."""
import argparse
from collections import Counter
from contextlib import ExitStack
import gzip
import hashlib
import json
from pathlib import Path

from encode_levels import chunk_bounds, make_samples, parse_line, parse_objects
from extract_features import parse_header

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


def build(cap, out):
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
            if not objects or parse_header(header).get("kA22", "0") not in {"0", "", "false"}:
                raise ValueError(f"Invalid classic level {lid}")
            # The design brief stays in the same <level> header the repo already uses.
            # Keep reference IDs, names, publishers and URLs out of the model input.
            meta = {"brief": r["prompt"], "theme": r["theme"], "diff": r["difficulty"], "game_type": "classic", "mode": r["start_mode"].lower()}
            samples = make_samples(objects, meta, max_chunks=cap)
            if samples[0]["chunk"] != 1 or samples[-1]["chunk"] != samples[-1]["n_chunks"]:
                raise ValueError(f"Missing boundary samples in {lid}")
            bounds = chunk_bounds(objects, 128)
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
    for split in handles:
        (out / f"{split}.jsonl.gz.tmp").replace(out / f"{split}.jsonl.gz")
    stats = {"levels": dict(counts), "chunks": dict(chunks), "difficulty": dict(tiers),
             "source_object_records": sum(r["object_records"] for r in records),
             "objects_representable_by_repo_encoder": encoded,
             "objects_in_completions_verified": sampled, "available_chunks": available,
             "max_chunks_per_level": cap, "objects_per_chunk": 128, "context_objects": 24,
             "unique_full_targets_sha256": len({r["sha256"] for r in records})}
    (out / "stats.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf8")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--max-chunks-per-level", type=int, default=200, help="0 includes every chunk; default matches encode_levels.py")
    p.add_argument("--out", type=Path, default=DATA)
    args = p.parse_args()
    if args.max_chunks_per_level == 1 or args.max_chunks_per_level < 0:
        p.error("Choose 0 or at least 2 chunks per level")
    build(args.max_chunks_per_level, args.out)

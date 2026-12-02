"""Export one complete, decoded level from the prompt catalog by its online ID."""
import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
import zlib

ROOT = Path(__file__).resolve().parent


def read_source(record):
    ref = record["source_record"]
    if record["target_source"] == "GDAI seed":
        url = f"https://raw.githubusercontent.com/DaRealDorseyBro/GDAI/{ref['commit']}/{quote(ref['path'])}"
        with urlopen(url, timeout=60) as response:
            return response.read(record["target_bytes"] + 1)
    first, size = ref["byte_start"], ref["byte_length"]
    last = first + size - 1
    url = (f"https://huggingface.co/datasets/yusp48/geometry-dash-levels/resolve/"
           f"{ref['revision']}/{ref['shard']}?range={first}-{last}")
    request = Request(url, headers={"Range": f"bytes={first}-{last}"})
    with urlopen(request, timeout=60) as response:
        if response.status != 206 or not response.headers.get("Content-Range", "").startswith(f"bytes {first}-{last}/"):
            raise ValueError("The archive did not return the indexed byte range")
        data = response.read(size + 1)
    if len(data) != size:
        raise ValueError("Incomplete archive record")
    row = json.loads(data)
    if int(row["level_id"]) != record["level_id"]:
        raise ValueError("Archive record ID mismatch")
    return zlib.decompress(base64.urlsafe_b64decode(row["level_string"] + "==="), 47)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("id", type=int)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--from-source", action="store_true", help="Read the pinned public source instead of the bundled copy")
    args = p.parse_args()
    with (ROOT / "dataset/prompted/levels.jsonl").open(encoding="utf8") as f:
        record = next((r for r in map(json.loads, f) if r["level_id"] == args.id), None)
    if record is None:
        p.error(f"{args.id} is outside this catalog")
    if args.from_source:
        data = read_source(record)
    else:
        path = ROOT / record["target_path"]
        data = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    if hashlib.sha256(data).hexdigest() != record["sha256"]:
        raise ValueError("Level content failed its SHA-256 check")
    args.output.write_bytes(data)
    print(f"{record['level_name']} [{args.id}] • {len(data):,} bytes")


if __name__ == "__main__":
    main()

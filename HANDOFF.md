# GDAI handoff

Written for an AI coding agent picking this project up, most likely on the user's NVIDIA machine
(RTX 3080 10GB, 64GB system RAM). Written Dec 1, 2026. Read the "Status" and "Next steps" sections first.

## Goal
Fine-tune an LLM with QLoRA (supervised fine-tuning) so that a prompt like
"make a hell themed extreme demon" produces a Geometry Dash level. Generation is chunk by chunk,
and the chunks are decoded back into a GD level string.

## Status (what is done vs. not)

| Piece | State |
|---|---|
| Level data (46 seed levels + 68 more, 114 total) | Done, in `dataset/prompted/` |
| Compact text encoding, chunking, decoding | Done. Round-trip verified on all 46 seed levels and, inside `build_prompt_dataset.py`, on every object of all 114 levels |
| Prompt dataset with hand-written briefs | Done (written by a collaborator, Sam). Rebuilt with a size-based chunker |
| Training script `train_qlora.py` | Written, **never run** (the author's machine is a Mac with no CUDA). Expect small API fixes |
| Generation script (brief -> chunks -> level) | **Not written** |
| Loading a decoded level into Geometry Dash | **Never done.** Playability is unknown |
| Evaluation beyond eval loss | Not done |

## Files

| File | Purpose |
|---|---|
| `train_qlora.py` | QLoRA training with TRL `SFTTrainer`. `--smoke` runs 10 steps and prints peak VRAM |
| `encode_levels.py` | Level string <-> compact text. `parse_objects`, `make_samples`, `decode_chunks`, `build_header`, `build_meta`. `--max-chunk-chars` / `--context-chars` cut by encoded size |
| `build_prompt_dataset.py` | Builds `dataset/prompted/*` from `levels.jsonl` (briefs, splits, target paths). Defaults: `--chunk-chars 2200 --context-chars 600 --context-objects 64 --max-chunks-per-level 200`. Takes about 90 s |
| `level_settings.py` | Reads a level's starting settings (bg, ground, line, speed, colors) from the header and turns them back into a header |
| `extract_features.py`, `cluster_themes.py` | Theme feature extraction and a classifier check. Exploratory, not needed for training |
| `scrape_levels.py` | Scrapes more demons from the GD servers (`getGJLevels21`, `downloadGJLevel22`). Only one search page was ever tested; no full scrape has run |
| `get_prompted_level.py` | Exports one full level from the catalog by ID |
| `read_objects.py`, `OBJECT_DATA.md`, `CCLocalLevels.dat` | Early notes and the user's own save file. Keep; not part of the pipeline |
| `dataset/prompted/` | The training data (see below). `README.md` there documents it in detail |
| `dataset/train.jsonl`, `dataset/val.jsonl` | **Legacy** 46-level set with object-count chunking. Do not train on these |
| `features/` | Output of `extract_features.py` (regenerated, fine) |

Scripts import each other, so run them as `python script.py` from the repo root. Do not use
`python -I`, which drops the script directory from the import path.

## The training data (`dataset/prompted/`)
- 114 classic demons: 98 train levels, 16 val levels, no level in both. Related levels (sequels)
  share a `split_group` and never cross the split. Val includes one Hell Themed Extreme Demon
  (Yatagarasu) so the user's example prompt can be evaluated.
- `train.jsonl.gz` has 17,522 rows and `val.jsonl.gz` has 2,986. Each row has `prompt` and `completion`
  strings, plus `level_id`, `level_name`, `chunk`, `n_chunks`, `n_objects`.
- **Prompt** = a header line, then `<section> i/N x=...`, `<context>`, the last few objects of the
  previous chunk, then `<generate>`. The header line is
  `<level> brief=<prose brief> | theme=... | diff=... | game_type=classic | mode=... | bg=.. | ground=.. | line=.. | speed_id=.. | speed=.. | bgcol=<hex> | groundcol=... | ...`.
  It deliberately has no level name, ID, publisher, duration or object count.
- **Completion** = one object per line, `<id> <dx> <y> [key=value ...]`, then `<end_chunk>` or
  `<end_level>` for the last chunk. `dx` is relative to the previous object (the first dx of a chunk is
  relative to the last context object). x and y are rounded to integers. Editor-only keys 20, 61 and 102
  are dropped. Objects are sorted by x.
- Chunks are cut by encoded size (2,200 characters max, 600 for context), not object count. Reason:
  object lines range from a few to 100+ tokens, and an object-count cut produced samples of 2k to 20k
  Qwen tokens. **Measured with the Qwen2.5 tokenizer: median 2,938 tokens, max 3,050.** Estimated 51M
  train tokens in total. The tokenizer splits every digit and space, so tokens are about 0.87 per character.
- Only 200 chunks per level are kept (spread evenly, always including first and last), so completions
  cover roughly 13% of all objects (1.13M of 8.5M).

## Decisions already made (do not re-litigate without a reason)
- **Base model:** `Qwen/Qwen2.5-1.5B` (base, not Instruct), 4-bit NF4 with LoRA r=32 on all-linear.
  Try 3B only if the smoke test shows headroom.
- **Loss on the completion only** (`completion_only_loss=True`), so the model learns objects, not prompts.
- **`<end_chunk>` / `<end_level>` are plain text**, not special tokens.
- **Speed mapping** (this was a bug that is now fixed): header `kA4` 0 = 1x, 1 = 0.5x, 2 = 2x, 3 = 3x, 4 = 4x.
- Decoded levels get a minimal header from `build_header(meta)`. The header round-trip (settings ->
  header -> settings) is lossless for all 114 levels, but a header has never been loaded in the game.

## Next steps
1. **Set up the environment** on the 3080 machine (Linux or WSL2 preferred):
   `pip install torch transformers trl peft bitsandbytes datasets accelerate`, plus `liger-kernel`
   (recommended; its chunked loss avoids a ~2.5 GB logits spike from Qwen's 152k vocab) and `flash-attn`.
2. **Copy over** `train_qlora.py` and `dataset/prompted/train.jsonl.gz` and `val.jsonl.gz`.
3. **Run `python train_qlora.py --smoke`.** Fix any API drift in the installed TRL/PEFT versions.
   Things to verify rather than assume: `completion_only_loss` works with plain-string
   `prompt`/`completion` columns in the installed TRL; whether an EOS token is appended to completions;
   `SFTConfig` argument names (`max_length`, `use_liger_kernel`, `eval_strategy`); `dtype=` vs `torch_dtype=`
   in `from_pretrained`. Record **peak VRAM and seconds per step**.
4. If VRAM allows, consider the 3B model or longer samples (rebuild with a larger `--chunk-chars`).
5. **Real run:** `python train_qlora.py --rows-per-level 40 --epochs 1` (3,920 rows). Watch eval loss.
6. **Write the generation script:** given a brief and starting settings, build the header line, then for
   each chunk build the prompt (`<section> i/N`, context = tail of previous output), generate until
   `<end_chunk>`/`<end_level>`, and feed the tail back. Decode with `encode_levels.decode_chunks`
   and report `n_bad_lines`. Choose N (number of chunks) from the difficulty.
7. **Evaluate:** validity rate (lines parse, objects count), then load a decoded level into GD to see
   whether it opens. Only a bot or playthrough can show playability, and none exists yet.

## Known problems and risks
- **Small, skewed data.** 114 levels. Only Hell (18), Nine Circles (17) and Tech (17) have real depth;
  29 other themes have 1 to 6 levels each. Expect heavy memorization. A rough target for theme and
  difficulty following is on the order of 1,000+ levels; the scraper exists to get there but has not been run.
- **Unverified training rights.** The dataset README says creator-by-creator permissions were not verified.
  The user must decide this before sharing any model.
- **Chunk-local learning.** SFT on short chunks teaches local patterns, not whole-level structure or pacing.
- **Rounding:** x and y are rounded to integers, which loses fine decoration positions (over half of
  objects have fractional x).
- **Eval loss is not quality.** It says nothing about whether output is playable or matches the brief.
- **VRAM fit is untested.** 3k tokens should be OK for 1.5B in 4-bit on 10GB; not measured.
- **Repo hygiene:** no `.gitignore`; `__pycache__/` is tracked in git. All of the latest work is
  uncommitted (rebuilt dataset, edits to `encode_levels.py` / `build_prompt_dataset.py`, `train_qlora.py`,
  the README edit).

## Working agreements with the user
- Tell the user what you plan to delete before deleting anything.
- Do not commit or push unless asked.
- Distinguish what you ran and verified from what you wrote but did not run.
- The user is time-insensitive and has 64 GB of RAM: slow-but-working beats fast-but-fragile.

## Report back with
Peak VRAM, seconds per step, the exact errors fixed, the eval loss curve, and a few decoded samples
(with the `n_bad_lines` count).

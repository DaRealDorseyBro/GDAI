# Classic Demon prompt dataset

Each of the 114 catalog records pairs an original English design brief with a complete, published Geometry Dash level. All 46 GDAI seed IDs are included, alongside 68 additional classic Demons. The reference levels span 85 publisher accounts. A publisher may represent a collaboration.

For example, the brief for **B** asks for a Medium Demon inside a beehive, with thickly outlined yellow bees, a giant bee on one side of the screen, spider jumps, and ship and UFO flight. Its target is level **34085027**, including the objects and triggers that build the hive and animate it.

## Files

| File | Contents |
| --- | --- |
| [PROMPTS.md](PROMPTS.md) | Read all 114 briefs by difficulty. Each entry links to its visual reference. |
| [levels.jsonl](levels.jsonl) | One row per level. Contains the brief, target path relative to the repository root, SHA-256, publisher, difficulty, theme, source version, split and inspection evidence. |
| train.jsonl.gz and val.jsonl.gz | GDAI-compatible prompt/completion examples. Read both as UTF-8 JSON Lines through gzip. |
| [targets](targets) | Full decoded targets for the 68 additions, compressed individually. Seed rows point to the repository's existing level_data.txt files. |
| [stats.json](stats.json) | Counts from the verified build, including source objects, encoded objects and objects in the exported completions. |

## Scope and evidence

| Difficulty | Levels | Train | Validation |
| --- | ---: | ---: | ---: |
| Easy Demon | 36 | 31 | 5 |
| Medium Demon | 20 | 17 | 3 |
| Hard Demon | 23 | 20 | 3 |
| Insane Demon | 9 | 8 | 1 |
| Extreme Demon | 26 | 22 | 4 |
| **Total** | **114** | **98** | **16** |

The prompts are retrospective annotations written for this dataset. Every entry was checked against the decoded object data, a community gameplay image and public metadata. The opening of Sonic Wave Unlimited was also inspected in the installed game. One image can establish details of the pictured section. Mode portals and trigger counts describe objects present in the file and can include alternate routes. Evaluation did not include full playthroughs.

All rows passed two classic-mode checks. Their public length code was between 0 and 4 and the level header's platformer flag was off or absent. Difficulty follows the public rating snapshot checked on December 1, 2026. The seed grouping is recorded separately in `seed_theme`. Tech City and Circulatum are both Medium Demons in this collection.

The added levels were selected for contrasting art direction and play, including scenic journeys, two-player duals, memory, rhythm, boss fights, temples, typography and character art. The corpus favors well-known levels and preserves the seeds' concentration in Hell, Nine Circles and Tech. An image may show a newer revision than the pinned geometry. Each entry records its visual reference and image digest.

## Using the data

Read the catalog and export a full source level from the repository root with Python 3.

```console
python get_prompted_level.py 34085027 -o bee-level.txt
```

The export uses the bundled target and checks its hash. Add `--from-source` to retrieve the pinned source. For archive entries the downloader requests just that level's byte range.

The supervised input includes the prose brief in the GDAI `<level>` header, the current `<section>`, prior object context and `<generate>`. The completion contains the current section's object records and its terminator. Level names, IDs and publisher names are metadata columns outside the prompt. The exporter uses the repository's 128-object chunks and up to 24 prior objects of context. Larger levels contribute up to 200 sections spaced across the course, including opening and ending sections. The level catalog always points to the full target.

```python
import gzip
import json

with gzip.open("dataset/prompted/train.jsonl.gz", "rt", encoding="utf-8") as stream:
    example = json.loads(next(stream))
    model_input = example["prompt"]
    supervised_output = example["completion"]
```

Use the provided split columns and files together. Sections from the same level stay together, as do identified sequels and closely related versions. This split is independent of the original seed-only dataset. Mixing those earlier training rows into this split can expose validation levels during training.

To rebuild every section without the per-level sampling cap, run the following from the repository root.

```console
python build_prompt_dataset.py --max-chunks-per-level 0 --out dataset/prompted_full
```

The native GDAI encoder rounds coordinates, drops editor-only properties and skips records its line format cannot represent. The bundled full targets preserve the original bytes and complete level headers. Chunk lengths are expressed in objects. Token lengths depend on the chosen base model and tokenizer.

## Sources

The 46 seed targets come from GDAI commit `b72931cde7630f8c9b8e4838bd8a0678787d14d6`. Each addition records its exact archive revision, shard and byte range. The source material credits the original publishers. No creator-by-creator training permissions were verified. [GDAI seed collection](https://github.com/DaRealDorseyBro/GDAI/tree/b72931cde7630f8c9b8e4838bd8a0678787d14d6/Geometry%20Dash%20Level%20Data%202) · [Geometry Dash Level Dataset](https://huggingface.co/datasets/yusp48/geometry-dash-levels/tree/e85bb2c726853700104b912b1c46db92cdd365f8) · [GDHistory metadata API](https://history.geometrydash.eu/api/) · [Level Thumbnails](https://levelthumbs.prevter.me/)

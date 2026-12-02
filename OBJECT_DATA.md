# Geometry Dash level object data: what we know so far

Notes from decoding `CCLocalLevels.dat`. Items marked **(unsure)** are guesses.

## How the file is encoded

```
CCLocalLevels.dat
  -> AES-256-ECB decrypt (key: ipu9TUv54yv]isFMh5@;t.5w34E2Ry@{)
  -> strip PKCS7 padding
  -> plist-style XML  (output/CCLocalLevels.xml, via decrypt.py)
  -> per level, field k4 = URL-safe base64 -> gzip -> level string
```

- The older Windows format (XOR key 11, then base64, then gzip) does **not** apply to this macOS file.
- The `.dat` size is a multiple of 16 bytes, which is what pointed to AES.
- To decode `k4`: replace `-` with `+` and `_` with `/`, base64 decode, then
  `zlib.decompress(data, 47)`. The 47 makes it auto-detect gzip or zlib.

## The XML layout

| Tag | Meaning |
|---|---|
| `<k>` | key name; its value is the next tag |
| `<i>` | integer |
| `<s>` | string |
| `<r>` | real (decimal) number |
| `<t />` | true |
| `<d>` | dictionary (nested group) |

Top level:
- `LLM_01`: the list of levels (`k_0`, `k_1`, ...)
- `LLM_02`: integer (`51` in our file), probably a counter **(unsure)**
- `LLM_03`: empty list, possibly folders **(unsure)**

Level fields we are fairly sure about:
- `k2`: level name
- `k5`: creator name
- `k4`: level data (encoded, see above)
- `k3`: description (absent when empty)

Other fields (`k95`, `k13`, `k14`, `k47`, `k119`, `k34`, ...) are not confirmed.
Possible meanings: `k95` is edit time in seconds, and `k119` and `k34` hold a recorded attempt **(unsure)**.

## Decoded `k4` string structure

```
<header> ; <object> ; <object> ; ...
```

- Everything before the first `;` is the **header**:
  - `kS38,...`: colour channels, separated by `|`
  - `kA42,1,kA63,0,...`: level settings
- Each part after that is one **object**.

## Object format

An object is a comma-separated list of `property,value` pairs:

```
1,8,2,195,3,15,155,1
```

| Property | Meaning | Confidence |
|---|---|---|
| `1` | Object ID (8 = standard spike) | confident |
| `2` | X position (units from left edge) | confident |
| `3` | Y position (units above ground) | confident |
| `155` | Unknown; looks editor-assigned | unsure |

Scale: one block is 30 units. A y of 15 is half a block up, which is where a ground-level object's centre sits.

## Example: the "Spike" level

- Name: `Spike`; creator: `Player`
- Header: 9 colour channels (1000-1002, 1004-1006, 1009, 1013, 1014) plus the `kA` settings. The `38` in `kS38` is not the channel count.
- **1 object**: ID 8 (spike) at x=195, y=15, about 6.5 blocks into the level

## Open questions

- What are properties like `155`? Do other levels use other properties (rotation, groups, colours, z-layer)?
- Which object IDs map to which objects? We only know 8 (spike).
- What do `LLM_02`, `LLM_03`, `k95`, `k119` and `k34` actually store?
- The earlier 74-level save file looked similar but was much larger. This one has only one level.

## Next steps

- Write every level's objects to a table (ID, x, y, other properties).
- Add an object ID to name lookup for common objects (block, spike, portal, ...).
- Optionally split each level into its own file.

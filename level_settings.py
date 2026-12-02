"""Read Geometry Dash start settings and express the main channels in a prompt."""

# These numbers are the familiar speed settings in the editor, not physical ratios.
SPEEDS = {"0": 1.0, "1": 0.5, "2": 2.0, "3": 3.0, "4": 4.0}
NAMED_COLORS = {
    1000: "bgcol", 1001: "groundcol", 1009: "ground2col", 1002: "linecol",
    1004: "objcol", 1003: "line3dcol", 1013: "mgcol", 1014: "mg2col",
}
LEGACY_CHANNELS = (1000, 1001, 1002, 1004, 1, 2, 3, 4, 1003)


def palette_header(header):
    """Preserve every source palette field once, including blending, opacity and HSV."""
    return {key: value for key, value in header.items()
            if key.startswith("kS") and key[2:].isdigit() and 1 <= int(key[2:]) <= 38}


def channel_properties(value):
    fields = value.split("_")
    return dict(zip(fields[::2], fields[1::2]))


def read_palette(header):
    """Read old to new so newer definitions win if a header contains both."""
    channels = {}
    for index, cid in enumerate(LEGACY_CHANNELS[:5]):
        start = 1 + 3 * index
        rgb = {str(i + 1): header[f"kS{start + i}"] for i in range(3)
               if f"kS{start + i}" in header}
        player = header.get(f"kS{16 + index}")
        if rgb or player:
            channels[cid] = {**rgb, "4": player or "0"}
    for index, cid in enumerate(LEGACY_CHANNELS, start=29):
        if value := header.get(f"kS{index}"):
            channels[cid] = channel_properties(value)
    for value in filter(None, header.get("kS38", "").split("|")):
        properties = channel_properties(value)
        if "6" in properties:
            channels[int(properties["6"])] = properties
    return channels


def initial_settings(header):
    speed_id = header.get("kA4", "0")
    result = {"bg": int(header.get("kA6", 1)), "ground": int(header.get("kA7", 1)),
              "line": int(header.get("kA17", 0)), "speed_id": int(speed_id),
              "speed": SPEEDS[speed_id]}
    channels = read_palette(header)
    # Include named channels, custom colors 1–4, and any channels they depend on.
    pending = list(NAMED_COLORS) + [1, 2, 3, 4]
    seen = set()
    for cid in pending:
        if cid in seen or cid not in channels:
            continue
        seen.add(cid)
        channel = channels[cid]
        player = channel.get("4")
        copied = int(channel.get("9") or 0)
        if player in ("1", "2"):
            color = f"player:{player}"
        elif copied:
            color = f"copy:{copied}"
            if hsv := channel.get("10"):
                color += f":{hsv}"
            pending.append(copied)
        else:
            color = bytes(int(channel.get(key, 255)) for key in ("1", "2", "3")).hex()
        result[NAMED_COLORS.get(cid, f"col{cid}")] = color
    return result


def encode_prompt_palette(meta):
    """Turn the compact starting colors back into kS38 channel definitions."""
    names = {name: cid for cid, name in NAMED_COLORS.items()}
    channels = []
    for name, color in meta.items():
        if name in names:
            cid = names[name]
        elif name.startswith("col") and name[3:].isdigit():
            cid = int(name[3:])
        else:
            continue
        if not color:
            continue
        if color.startswith("player:"):
            fields = f"4_{int(color[7:])}"
        elif color.startswith("copy:"):
            pieces = color.split(":", 2)
            fields = f"9_{int(pieces[1])}"
            if len(pieces) == 3:
                fields += f"_10_{pieces[2]}"
        elif len(color) == 6:
            red, green, blue = bytes.fromhex(color)
            fields = f"1_{red}_2_{green}_3_{blue}_4_-1"
        else:
            continue
        channels.append(f"{fields}_6_{cid}_7_1_15_1_18_0_8_1")
    return "|".join(channels)

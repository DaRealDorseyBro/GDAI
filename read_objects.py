"""Read Geometry Dash level objects and spell out every property/flag.

Usage:
  python read_objects.py "<level folder or level_data.txt>" [--limit N]
  python read_objects.py --summary "<collection folder>"      # property usage across all levels

Property names come from the GDDocs level-object page:
https://github.com/gd-programming/gd.docs/blob/main/docs/resources/client/level-components/level-object.md
Keys not in that table (newer 2.2 properties, e.g. 155) are shown as key<N>.
"""
import base64
import collections
import sys
from pathlib import Path

# key: (name, type)   types: int float bool enum ints(list '.') hsv text
P = {
    1: ("object_id", "int"), 2: ("x", "float"), 3: ("y", "float"),
    4: ("flipped_x", "bool"), 5: ("flipped_y", "bool"), 6: ("rotation", "float"),
    7: ("red", "int"), 8: ("green", "int"), 9: ("blue", "int"), 10: ("duration", "float"),
    11: ("touch_triggered", "bool"), 12: ("secret_coin_id", "int"),
    13: ("special_object_checked", "bool"), 14: ("tint_ground", "bool"),
    15: ("player_color_1", "bool"), 16: ("player_color_2", "bool"), 17: ("blending", "bool"),
    19: ("color_channel_id_1.9", "int"), 20: ("editor_layer_1", "int"),
    21: ("main_color_channel", "int"), 22: ("secondary_color_channel", "int"),
    23: ("target_color_id", "int"), 24: ("z_layer", "int"), 25: ("z_order", "int"),
    28: ("offset_x", "int"), 29: ("offset_y", "int"), 30: ("easing", "enum"),
    31: ("text", "text"), 32: ("scale", "float"), 33: ("group_id", "int"),
    34: ("group_parent", "bool"), 35: ("opacity", "float"), 36: ("x_position_lock?", "bool"),
    41: ("main_hsv_enabled", "bool"), 42: ("secondary_hsv_enabled", "bool"),
    43: ("main_hsv", "hsv"), 44: ("secondary_hsv", "hsv"),
    45: ("fade_in", "float"), 46: ("hold", "float"), 47: ("fade_out", "float"),
    48: ("pulse_mode", "enum"), 49: ("copied_color_hsv", "hsv"), 50: ("copied_color_id", "int"),
    51: ("target_group_id", "int"), 52: ("pulse_target_type", "enum"),
    54: ("yellow_portal_y_offset", "float"), 55: ("teleport_portal_ease", "bool"),
    56: ("activate_group", "bool"), 57: ("groups", "ints"), 58: ("lock_to_player_x", "bool"),
    59: ("lock_to_player_y", "bool"), 60: ("copy_opacity", "bool"), 61: ("editor_layer_2", "int"),
    62: ("spawn_triggered", "bool"), 63: ("spawn_delay", "float"), 64: ("dont_fade", "bool"),
    65: ("main_only", "bool"), 66: ("detail_only", "bool"), 67: ("dont_enter", "bool"),
    68: ("degrees", "int"), 69: ("times_360", "int"), 70: ("lock_object_rotation", "bool"),
    71: ("secondary_group_id", "int"), 72: ("x_mod", "float"), 73: ("y_mod", "float"),
    74: ("follow_player_y_flag?", "bool"), 75: ("strength", "float"), 76: ("animation_id", "int"),
    77: ("count", "int"), 78: ("subtract_count", "bool"), 79: ("pickup_mode", "enum"),
    80: ("item_block_id", "int"), 81: ("hold_mode", "bool"), 82: ("toggle_mode", "enum"),
    84: ("interval", "float"), 85: ("easing_rate", "float"), 86: ("exclusive", "bool"),
    87: ("multi_trigger", "bool"), 88: ("comparison", "enum"), 89: ("dual_mode", "bool"),
    90: ("speed", "float"), 91: ("follow_delay", "float"), 92: ("y_offset", "float"),
    93: ("trigger_on_exit", "bool"), 94: ("dynamic_block", "bool"), 95: ("block_b_id", "int"),
    96: ("disable_glow", "bool"), 97: ("custom_rotation_speed", "float"),
    98: ("disable_rotation", "bool"), 99: ("multi_activate_orbs", "bool"),
    100: ("enable_use_target", "bool"), 101: ("target_pos_coordinates", "enum"),
    102: ("editor_disable", "bool"), 103: ("high_detail", "bool"),
    104: ("multi_activate_triggers", "bool"), 105: ("max_speed", "float"),
    106: ("randomize_start", "bool"), 107: ("animation_speed", "float"),
    108: ("linked_group_id", "int"),
}

# Object names we're reasonably sure of; everything else prints as just the ID.
OBJECT_NAMES = {1: "Standard Block", 8: "Spike"}


def fmt(key, raw):
    name, typ = P.get(key, (f"key{key}", "raw"))
    if typ == "bool":
        return name if raw == "1" else f"{name}=false"   # flags print bare when set
    if typ == "text":
        try:
            raw = repr(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode())
        except Exception:
            pass
    if typ == "ints":
        raw = "[" + ",".join(raw.split(".")) + "]"
    if typ == "hsv":
        h, s, v, sc, vc = (raw.split("a") + ["", "", "", ""])[:5]
        raw = f"h{h} s{s} v{v}" + (" (s checked)" if sc == "1" else "") + (" (v checked)" if vc == "1" else "")
    return f"{name}={raw}"


def records(text):
    """Yield (properties_in_order) for each object after the header."""
    for rec in text.split(";")[1:]:
        if not rec:
            continue
        it = rec.split(",")
        yield list(zip(it[::2], it[1::2]))


def read_level(path, limit=None):
    text = Path(path).read_text()
    lines = [f"# {path}", ""]
    count = 0
    for props in records(text):
        count += 1
        if limit and count > limit:
            lines.append(f"... stopped after {limit} objects (use --limit to change)")
            break
        d = {int(k): v for k, v in props if k.lstrip("-").isdigit()}
        oid = int(d.get(1, 0))
        label = OBJECT_NAMES.get(oid, "")
        head = f"#{count:<6} id {oid}" + (f" ({label})" if label else "")
        pos = f"x={d.get(2, '?')} y={d.get(3, '?')}"
        rest = [fmt(k, v) for k, v in d.items() if k not in (1, 2, 3)]
        lines.append(f"{head:<30} {pos:<22} " + ("| " + "  ".join(rest) if rest else ""))
    return lines


def summary(base):
    import json
    m = json.load(open(Path(base) / "manifest.json"))
    use, unknown = collections.Counter(), collections.Counter()
    for L in m["levels"]:
        for props in records((Path(base) / L["folder"] / "level_data.txt").read_text()):
            for k, _ in props:
                if k.lstrip("-").isdigit():
                    use[int(k)] += 1
                    if int(k) not in P:
                        unknown[int(k)] += 1
    print("Most-used known properties:")
    for k, n in [(k, n) for k, n in use.most_common() if k in P][:25]:
        print(f"  {k:>4} {P[k][0]:<26} {n:>9}")
    print(f"\nProperties NOT in the docs table ({len(unknown)} keys), by use:")
    for k, n in unknown.most_common(30):
        print(f"  {k:>4} {n:>9}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "--summary":
        summary(a[1])
        sys.exit()
    limit = int(a[a.index("--limit") + 1]) if "--limit" in a else None
    target = Path(a[0])
    if target.is_dir():
        target = target / "level_data.txt"
    out = Path(__file__).resolve().parent / "output" / "objects"
    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"{target.parent.name}.txt"
    dest.write_text("\n".join(read_level(target, limit)) + "\n")
    print(f"Wrote {dest}")

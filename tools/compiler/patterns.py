"""Marker patterns and colour tables the lexer and checks share (design 1.5/1.6)."""

from __future__ import annotations

import re
from pathlib import Path

SPEEDS = "fastest|faster|fast|slowest|slower|slow"
PACE_PATTERN = re.compile(rf"/({SPEEDS}|pace \d+\s?(ms|s))", re.IGNORECASE)
META_PACE_PATTERN = re.compile(rf"^({SPEEDS}|\d+\s?(ms|s))$", re.IGNORECASE)


NAMED_COLOURS = Path("site/named_colours").read_text().lower().splitlines()

# CSS3 name -> RGB, generated once and vendored so the contrast check can
# compute WCAG luminance without PIL (design 4.1)
COLOUR_RGB = {
    "aliceblue": (240, 248, 255),
    "antiquewhite": (250, 235, 215),
    "aquamarine": (127, 255, 212),
    "aqua": (0, 255, 255),
    "azure": (240, 255, 255),
    "beige": (245, 245, 220),
    "bisque": (255, 228, 196),
    "black": (0, 0, 0),
    "blanchedalmond": (255, 235, 205),
    "blueviolet": (138, 43, 226),
    "blue": (0, 0, 255),
    "brown": (165, 42, 42),
    "burlywood": (222, 184, 135),
    "cadetblue": (95, 158, 160),
    "chartreuse": (127, 255, 0),
    "chocolate": (210, 105, 30),
    "coral": (255, 127, 80),
    "cornflowerblue": (100, 149, 237),
    "cornsilk": (255, 248, 220),
    "crimson": (220, 20, 60),
    "cyan": (0, 255, 255),
    "darkblue": (0, 0, 139),
    "darkcyan": (0, 139, 139),
    "darkgoldenrod": (184, 134, 11),
    "darkgray": (169, 169, 169),
    "darkgreen": (0, 100, 0),
    "darkgrey": (169, 169, 169),
    "darkkhaki": (189, 183, 107),
    "darkmagenta": (139, 0, 139),
    "darkolivegreen": (85, 107, 47),
    "darkorange": (255, 140, 0),
    "darkorchid": (153, 50, 204),
    "darkred": (139, 0, 0),
    "darksalmon": (233, 150, 122),
    "darkseagreen": (143, 188, 143),
    "darkslateblue": (72, 61, 139),
    "darkslategray": (47, 79, 79),
    "darkslategrey": (47, 79, 79),
    "darkturquoise": (0, 206, 209),
    "darkviolet": (148, 0, 211),
    "deeppink": (255, 20, 147),
    "deepskyblue": (0, 191, 255),
    "dimgray": (105, 105, 105),
    "dimgrey": (105, 105, 105),
    "dodgerblue": (30, 144, 255),
    "firebrick": (178, 34, 34),
    "floralwhite": (255, 250, 240),
    "forestgreen": (34, 139, 34),
    "fuchsia": (255, 0, 255),
    "gainsboro": (220, 220, 220),
    "ghostwhite": (248, 248, 255),
    "goldenrod": (218, 165, 32),
    "gold": (255, 215, 0),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "greenyellow": (173, 255, 47),
    "green": (0, 128, 0),
    "honeydew": (240, 255, 240),
    "hotpink": (255, 105, 180),
    "indianred": (205, 92, 92),
    "indigo": (75, 0, 130),
    "ivory": (255, 255, 240),
    "khaki": (240, 230, 140),
    "lavenderblush": (255, 240, 245),
    "lavender": (230, 230, 250),
    "lawngreen": (124, 252, 0),
    "lemonchiffon": (255, 250, 205),
    "lightblue": (173, 216, 230),
    "lightcoral": (240, 128, 128),
    "lightcyan": (224, 255, 255),
    "lightgoldenrodyellow": (250, 250, 210),
    "lightgray": (211, 211, 211),
    "lightgrey": (211, 211, 211),
    "lightgreen": (144, 238, 144),
    "lightpink": (255, 182, 193),
    "lightsalmon": (255, 160, 122),
    "lightseagreen": (32, 178, 170),
    "lightskyblue": (135, 206, 250),
    "lightslategray": (119, 136, 153),
    "lightslategrey": (119, 136, 153),
    "lightsteelblue": (176, 196, 222),
    "lightyellow": (255, 255, 224),
    "limegreen": (50, 205, 50),
    "lime": (0, 255, 0),
    "linen": (250, 240, 230),
    "magenta": (255, 0, 255),
    "maroon": (128, 0, 0),
    "mediumaquamarine": (102, 205, 170),
    "mediumblue": (0, 0, 205),
    "mediumorchid": (186, 85, 211),
    "mediumpurple": (147, 112, 219),
    "mediumseagreen": (60, 179, 113),
    "mediumslateblue": (123, 104, 238),
    "mediumspringgreen": (0, 250, 154),
    "mediumturquoise": (72, 209, 204),
    "mediumvioletred": (199, 21, 133),
    "midnightblue": (25, 25, 112),
    "mintcream": (245, 255, 250),
    "mistyrose": (255, 228, 225),
    "moccasin": (255, 228, 181),
    "navajowhite": (255, 222, 173),
    "navy": (0, 0, 128),
    "oldlace": (253, 245, 230),
    "olivedrab": (107, 142, 35),
    "olive": (128, 128, 0),
    "orangered": (255, 69, 0),
    "orange": (255, 165, 0),
    "orchid": (218, 112, 214),
    "palegoldenrod": (238, 232, 170),
    "palegreen": (152, 251, 152),
    "paleturquoise": (175, 238, 238),
    "palevioletred": (219, 112, 147),
    "papayawhip": (255, 239, 213),
    "peachpuff": (255, 218, 185),
    "peru": (205, 133, 63),
    "pink": (255, 192, 203),
    "plum": (221, 160, 221),
    "powderblue": (176, 224, 230),
    "purple": (128, 0, 128),
    "rebeccapurple": (102, 51, 153),
    "red": (255, 0, 0),
    "rosybrown": (188, 143, 143),
    "royalblue": (65, 105, 225),
    "saddlebrown": (139, 69, 19),
    "salmon": (250, 128, 114),
    "sandybrown": (244, 164, 96),
    "seagreen": (46, 139, 87),
    "seashell": (255, 245, 238),
    "sienna": (160, 82, 45),
    "silver": (192, 192, 192),
    "skyblue": (135, 206, 235),
    "slateblue": (106, 90, 205),
    "slategray": (112, 128, 144),
    "slategrey": (112, 128, 144),
    "snow": (255, 250, 250),
    "springgreen": (0, 255, 127),
    "steelblue": (70, 130, 180),
    "tan": (210, 180, 140),
    "teal": (0, 128, 128),
    "thistle": (216, 191, 216),
    "tomato": (255, 99, 71),
    "turquoise": (64, 224, 208),
    "violet": (238, 130, 238),
    "wheat": (245, 222, 179),
    "whitesmoke": (245, 245, 245),
    "white": (255, 255, 255),
    "yellowgreen": (154, 205, 50),
    "yellow": (255, 255, 0),
}
HEX_COLOURS = r"#(?:[0-9a-f]{3}){1,2}"
COLOUR_PATTERN = re.compile(
    rf"/({'|'.join(NAMED_COLOURS)}|reset|colour {HEX_COLOURS})", re.IGNORECASE
)
META_COLOUR_PATTERN = re.compile(
    rf"^({'|'.join(NAMED_COLOURS)}|reset|{HEX_COLOURS})$", re.IGNORECASE
)
BACKGROUND_COLOUR_PATTERN = re.compile(
    rf"^/background ({'|'.join(NAMED_COLOURS)}|reset|{HEX_COLOURS})"
    rf"(?: (fade|cut))?$",
    re.IGNORECASE,
)

EFFECT_PATTERN = re.compile(r"/(bounce|blink|glow|wave)", re.IGNORECASE)
META_EFFECT_PATTERN = re.compile(rf"^{EFFECT_PATTERN.pattern[1:]}$", re.IGNORECASE)

POV_PATTERN = re.compile(r"/pov (\w+)", re.IGNORECASE)
META_POV_PATTERN = re.compile(r"^\w+$")

MESSAGE_PATTERN = re.compile(r"/message(-unsent)? \w+", re.IGNORECASE)
MESSAGE_UNSENT_PATTERN = re.compile(r"/message-unsent \w+", re.IGNORECASE)
MESSAGE_LINE_PATTERN = re.compile(r"/message \w+", re.IGNORECASE)
META_MESSAGE_PATTERN = re.compile(r"^\w+$")

MESSAGE_TITLE_PATTERN = re.compile(r"^/message-title ([^/]+)$", re.IGNORECASE)
META_MESSAGE_TITLE_PATTERN = re.compile(r"^.+$")

# messaging lifecycle (design 4.39): a prose payload rides beside the marker and
# counts like a message body, so edit/delete/day/time strip only the marker
# word; react/reply/target/recap/read are structural and take their whole line
# out of the walk. The bare required-payload forms never reach here - they fail
# at lex first.
EDIT_PATTERN = re.compile(r"^/edit\b", re.IGNORECASE)
DELETE_PATTERN = re.compile(r"^/delete\b", re.IGNORECASE)
MESSAGE_DELETED_PATTERN = re.compile(r"^/message-deleted ([\w-]+)", re.IGNORECASE)
REACT_PATTERN = re.compile(r"^/react .+$", re.IGNORECASE)
REPLY_PATTERN = re.compile(r"^/reply(?: ([\w-]+))?$", re.IGNORECASE)
TARGET_PATTERN = re.compile(r"^/target ([\w-]+)$", re.IGNORECASE)
RECAP_PATTERN = re.compile(r"^/recap(?: ([1-9]\d*))?$", re.IGNORECASE)
DAY_PATTERN = re.compile(r"^/day\b", re.IGNORECASE)
TIME_PATTERN = re.compile(r"^/time\b", re.IGNORECASE)
READ_PATTERN = re.compile(r"^/read$", re.IGNORECASE)

# inline spans in a bubble (design 4.39): strip the marker, keep the prose
IMAGE_PATTERN = re.compile(r"/image ([\w.-]+)", re.IGNORECASE)
EDITED_PATTERN = re.compile(r"/edited\b", re.IGNORECASE)

# letters and handwriting (design 4.23): whole line, text required, so a bare
# `/letter` matches nothing and falls through to unknown_markers
LETTER_PATTERN = re.compile(r"^/letter (.+)$", re.IGNORECASE)
HANDWRITING_PATTERN = re.compile(r"^/handwriting (.+)$", re.IGNORECASE)

# annotations (design 4.26): same shape, same rule - a bare marker is not
# the marker, and the prose rides a literal token beside the mk
NOTE_PATTERN = re.compile(r"^/note (.+)$", re.IGNORECASE)
ASIDE_PATTERN = re.compile(r"^/aside (.+)$", re.IGNORECASE)
JOURNAL_PATTERN = re.compile(r"^/journal (.+)$", re.IGNORECASE)

PAUSE_PATTERN = re.compile(r"^/pause \d+\s?(?:ms|s)$", re.IGNORECASE)

BACKGROUND_EFFECTS_PATTERN = re.compile(
    r"^/(" + r"focus (?:\d+(\.\d+)?\%|reset)|effect reset" + ")",
    re.IGNORECASE,
)

WEATHER_TYPES = "rain|snow|fog|fireflies|sunny|clear|none"
WEATHER_PATTERN = re.compile(rf"^/({WEATHER_TYPES})$", re.IGNORECASE)
META_WEATHER_PATTERN = re.compile(rf"^({WEATHER_TYPES})$", re.IGNORECASE)

SFX_PATTERN = re.compile(r"^/sfx ([\w.-]+)$", re.IGNORECASE)

# the typewriter blip the following lines tap while they type (design 4.8)
VOICE_PATTERN = re.compile(r"^/voice ([\w.-]+)$", re.IGNORECASE)

# a looping sound bed under the music, set from a line (design 4.24)
AMBIENCE_PATTERN = re.compile(r"^/ambience ([\w.-]+)$", re.IGNORECASE)

# line-only structural markers for /if blocks
IF_PATTERN = re.compile(r"^/if\s+(.+)$", re.IGNORECASE)
ELSE_PATTERN = re.compile(r"^/else$", re.IGNORECASE)
ENDIF_PATTERN = re.compile(r"^/endif$", re.IGNORECASE)

# inline choice blocks and anchors (design 1.3/1.6)
ANCHOR_PATTERN = re.compile(r"^/anchor ([\w-]+)$", re.IGNORECASE)
CHOICES_PATTERN = re.compile(r"^/choices$", re.IGNORECASE)
ENDCHOICES_PATTERN = re.compile(r"^/endchoices$", re.IGNORECASE)

# inline text entry (design 4.6): the whole line asks for one string var
INPUT_PATTERN = re.compile(r"^/input ([\w-]+)$", re.IGNORECASE)

# sprite stage markers (design 4.7): whole line, and the position is strict so
# a misspelt slot never matches and falls through to unknown_markers
SPRITE_POSITIONS = ("left", "center", "right")
SPRITE_EXTENSIONS = ("png", "webp", "svg", "gif", "jpg", "jpeg", "avif")
SHOW_PATTERN = re.compile(
    rf"^/show ([\w-]+)(?:@({'|'.join(SPRITE_POSITIONS)}))?$", re.IGNORECASE
)
EXPR_PATTERN = re.compile(r"^/expr ([\w-]+)(?:@([\w-]+))?$", re.IGNORECASE)
HIDE_PATTERN = re.compile(r"^/hide ([\w-]+)$", re.IGNORECASE)

# sprite juice markers (design 4.13): whole line, and every value is strict
# so a misspelt one never matches and falls through to unknown_markers
MOVE_PATTERN = re.compile(r"^/move(?: (left|right|off))?$", re.IGNORECASE)
FLIP_PATTERN = re.compile(r"^/flip ([\w-]+)$", re.IGNORECASE)
SHAKE_PATTERN = re.compile(r"^/shake(?: (\d+(?:\.\d+)?))?$", re.IGNORECASE)
FLASH_PATTERN = re.compile(
    rf"^/flash(?: ({'|'.join(NAMED_COLOURS)}|{HEX_COLOURS}))?$", re.IGNORECASE
)

_sprite_files: dict[str, str | None] = {}


def sprite_file(name: str, expr: str | None = None) -> str | None:
    """the file a sprite name resolves to, or None when it ships no picture

    A name is `<name>.<ext>` and an expression `<name>-<expr>.<ext>`, first
    extension in SPRITE_EXTENSIONS that exists wins; the answer is cached for
    the build (the watcher rebuilds in a fresh process).
    """
    stem = f"{name}-{expr}" if expr else name
    if stem not in _sprite_files:
        folder = Path("site/sprites")
        _sprite_files[stem] = next(
            (
                f"{stem}.{ext}"
                for ext in SPRITE_EXTENSIONS
                if (folder / f"{stem}.{ext}").is_file()
            ),
            None,
        )
    return _sprite_files[stem]


# line-only effect markers (design 1.6): the whole line is one effect
EFFECT_LINE_PREFIXES = (
    "/set ",
    "/clear ",
    "/roll ",
    "/push ",
    "/pop ",
    "/mood ",
    "/rel ",
    "/decaymod",
    "/decaymodrel",
    "/decayreset",
)
EFFECT_LINE_STRIP = re.compile(
    r"^/(?:set .+|clear [\w-]+|roll [\w-]+ \d+d\d+(?:[+-]\d+)?|push .+|pop .+|mood .+|rel .+|decayreset|decaymod .+|decaymodrel .+)$",
    re.IGNORECASE,
)

# values that mean "turn it off" rather than naming a file
CLEAR_VALUES = {"none", "reset", "clear"}

# scene atmosphere markers (design 4.14): the wash, the accent and the frame;
# colours stay as strict as /background's, the mood terms take anything and
# scene_values rejects a bad grammar with the line printed. `off` is the
# markers' own word and `false` is what yaml hands back when frontmatter
# writes `off` or `no`, so all four mean clear on either side of the wire
SCENE_CLEAR_WORDS = CLEAR_VALUES | {"off", "false"}
_CLEAR_WORDS = "|".join(sorted(SCENE_CLEAR_WORDS))
ATMOSPHERE_PATTERN = re.compile(
    rf"^/atmosphere ({'|'.join(NAMED_COLOURS)}|{HEX_COLOURS}|{_CLEAR_WORDS})$",
    re.IGNORECASE,
)
ACCENT_PATTERN = re.compile(
    rf"^/accent ({'|'.join(NAMED_COLOURS)}|{HEX_COLOURS}|{_CLEAR_WORDS})$",
    re.IGNORECASE,
)
ATMOSPHERE_MOOD_PATTERN = re.compile(r"^/atmosphere-mood (.+)$", re.IGNORECASE)
ACCENT_MOOD_PATTERN = re.compile(r"^/accent-mood (.+)$", re.IGNORECASE)
BARS_PATTERN = re.compile(r"^/bars(?: (on|off))?$", re.IGNORECASE)

# delayed effects (design 4.15): a plain integer count - arithmetic on it is
# P18 - and the rest of the line can only be an effect, so it takes the 1.5
# grammar verbatim; a zero count lexes and delayed_effects rejects it with
# the line printed, and an effect that does not parse fails at lex time
AFTER_PATTERN = re.compile(r"^/after (\d+) (.+)$", re.IGNORECASE)
AFTER_CLEAR_PATTERN = re.compile(r"^/after (clear|none|reset|off)$", re.IGNORECASE)

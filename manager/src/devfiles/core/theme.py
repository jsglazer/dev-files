"""Turns a DevStyle profile into colours for a terminal, which has no transparency."""

import re

_TOKEN = re.compile(r"--ds-([a-z0-9-]+)\s*:\s*([^;{}]+);")
_HEX = re.compile(r"#([0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})")
_PART = r"\s*(\d+(?:\.\d+)?)\s*"
_RGB = re.compile(rf"rgba?\({_PART},{_PART},{_PART}(?:,\s*([\d.]+)\s*)?\)")
Color = tuple[int, int, int, float]


def parse(css: str) -> dict[str, Color]:
    """The colour tokens of a profile. Other tokens and anything unreadable are left out."""
    colors = {}
    for name, value in _TOKEN.findall(re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)):
        color = _color(value.strip())
        if color:
            colors[name] = color
    return colors


def is_dark(css: str) -> bool:
    return "appearance=dark" in css.partition("*/")[0]


def _color(value: str) -> Color | None:
    if match := _HEX.fullmatch(value):
        digits = match[1]
        if len(digits) < 6:
            digits = "".join(digit * 2 for digit in digits)
        red, green, blue = (int(digits[index : index + 2], 16) for index in (0, 2, 4))
        return red, green, blue, int(digits[6:], 16) / 255 if len(digits) == 8 else 1.0
    if match := _RGB.fullmatch(value):
        red, green, blue = (min(255, round(float(part))) for part in match.groups()[:3])
        try:
            return red, green, blue, min(1.0, float(match[4])) if match[4] else 1.0
        except ValueError:
            return None
    return None


def flatten(css: str, default_css: str) -> dict[str, str]:
    """Every colour token as #rrggbb. Missing ones come from the default profile."""
    own = parse(css)
    if "muted" in own:
        # Profiles from before DevStyle 1.0.8 have no path colour.
        own.setdefault("path", own["muted"])
    if "selection" in own:
        # Profiles from before DevStyle 1.0.9 have no colour for headings.
        own.setdefault("heading-bg", own["selection"])
    colors = {**parse(default_css), **own}
    base = colors["bg"][:3]
    return {name: _over(color, base) for name, color in colors.items()}


def _over(color: Color, base: tuple[int, int, int]) -> str:
    alpha = color[3]
    mixed = (round(part * alpha + below * (1 - alpha)) for part, below in zip(color[:3], base, strict=True))
    return "#" + "".join(f"{part:02x}" for part in mixed)

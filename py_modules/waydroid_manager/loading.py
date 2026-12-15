"""Choose and style the loading screen shown on the bottom screen while Android starts."""

from dataclasses import dataclass
import base64
import io
import os
from pathlib import Path
import re

from .apps import app_exports
from .icon_cache import IconCache, source_digest
from .state import StateStore

LOGO = Path(__file__).with_name("waydroid-logo.svg")
FALLBACK_COLORS = ("#292929", "#171717")

LABELS = {
    "en": {"starting": "Starting Waydroid", "booting": "Starting Android", "opening": "Launching {name}"},
    "pt": {"starting": "Iniciando o Waydroid", "booting": "Iniciando o Android", "opening": "Iniciando o {name}"},
}


@dataclass(frozen=True)
class LoadingTarget:
    name: str
    package: str | None
    icon: bytes | None
    companion: str | None = None


def uses_bottom_screen(state: dict, package: str | None) -> bool:
    return StateStore.launch_mode(state, package) != "top"


def load_target(home: Path, data_home: Path, state: dict, package: str | None) -> LoadingTarget | None:
    """The launched app, with its companion name when the launch has one."""
    if not uses_bottom_screen(state, package):
        return None
    export = next(app_exports(home, package, data_home=data_home), None) if package else None
    if export is None:
        return LoadingTarget("Waydroid", None, None)
    companion = state["companions"].get(package) if StateStore.second_screen_enabled(state, package) else None
    companion_export = next(app_exports(home, companion, data_home=data_home), None) if companion else None
    icon = None
    cached = IconCache(home).get(package, source_digest(export.icon))
    if cached:
        icon = base64.b64decode(cached.partition(",")[2])
    else:
        try:
            icon = Path(export.icon).read_bytes()
        except OSError:
            pass
    return LoadingTarget(export.name, package, icon, companion_export.name if companion_export else None)


def language(home: Path) -> str:
    """Steam's interface language, which the plugin UI follows, or the host locale."""
    try:
        match = re.search(r'"language"\s+"([a-z]+)"', (home / ".steam/registry.vdf").read_text(errors="replace"))
    except OSError:
        match = None
    if match:
        return "pt" if match[1] in ("brazilian", "portuguese") else "en"
    return (os.environ.get("LC_ALL") or os.environ.get("LANG") or "en")[:2]


def label(language: str, stage: str, name: str) -> str:
    texts = LABELS.get(language[:2].lower(), LABELS["en"])
    return texts.get(stage, texts["starting"]).format(name=name)


def icon_background(icon) -> tuple[str, str]:
    """Pick the banner gradient from the icon's dominant color, like the generated artwork."""
    sample = icon.convert("RGBA").resize((32, 32))
    colors: dict[int, list[int]] = {}
    for red, green, blue, alpha in sample.getdata():
        if alpha < 192:
            continue
        key = ((red >> 5) * 8 + (green >> 5)) * 8 + (blue >> 5)
        entry = colors.setdefault(key, [0, 0, 0, 0])
        entry[0] += 1
        entry[1] += red
        entry[2] += green
        entry[3] += blue
    palette = list(colors.values())
    colorful = [c for c in palette if max(c[1:]) - min(c[1:]) >= c[0] * 24]
    dominant = max(colorful or palette, key=lambda c: c[0], default=None)
    if dominant is None:
        return FALLBACK_COLORS
    scale = dominant[0] * 255
    red, green, blue = (value / scale for value in dominant[1:])
    high, low = max(red, green, blue), min(red, green, blue)
    chroma = high - low
    lightness = (high + low) / 2
    if chroma == 0:
        hue = 0.0
    elif high == red:
        hue = (green - blue) / chroma
    elif high == green:
        hue = 2 + (blue - red) / chroma
    else:
        hue = 4 + (red - green) / chroma
    saturation = min(100, max(60, 100 * chroma / (1 - abs(2 * lightness - 1)) + 20)) if chroma else 0
    top = max(18, min(32, lightness * 48))
    return hsl(hue * 60, saturation, top), hsl(hue * 60, saturation, top * 0.66)


def hsl(hue: float, saturation: float, lightness: float) -> str:
    import colorsys
    red, green, blue = colorsys.hls_to_rgb((hue % 360) / 360, lightness / 100, saturation / 100)
    return "#{:02x}{:02x}{:02x}".format(round(red * 255), round(green * 255), round(blue * 255))


def _rgb(value: str) -> tuple[float, float, float]:
    return tuple(int(value[index:index + 2], 16) / 255 for index in (1, 3, 5))


def _luminosity(color) -> float:
    return 0.3 * color[0] + 0.59 * color[1] + 0.11 * color[2]


def _color_blend(source, backdrop: float):
    """Apply the backdrop's luminosity to the source color, like the canvas "color" blend mode."""
    shift = backdrop - _luminosity(source)
    color = [value + shift for value in source]
    lightness, low, high = _luminosity(color), min(color), max(color)
    if low < 0:
        color = [lightness + (value - lightness) * lightness / (lightness - low) for value in color]
    if high > 1:
        color = [lightness + (value - lightness) * (1 - lightness) / (high - lightness) for value in color]
    return color


def banner_background(icon, size: tuple[int, int]):
    """Render the backdrop of the generated banners: blurred gray icon tinted by the icon's gradient."""
    from PIL import Image, ImageFilter, ImageOps
    width, height = size
    detail = max(1, round(max(width, height) / 220))
    small = (max(width // detail, 1), max(height // detail, 1))
    top, bottom = (_rgb(value) for value in icon_background(icon))
    blur = min(small) * 0.08
    scale = max((small[0] + blur * 6) / icon.width, (small[1] + blur * 6) / icon.height)
    cover = icon.convert("RGBA").resize((max(round(icon.width * scale), 1), max(round(icon.height * scale), 1)))
    layer = Image.new("RGBA", small, "#171717")
    layer.alpha_composite(cover, ((small[0] - cover.width) // 2, (small[1] - cover.height) // 2))
    gray = ImageOps.grayscale(layer.convert("RGB")).filter(ImageFilter.GaussianBlur(blur))
    gray = gray.point(lambda value: max(0, min(255, (value * 0.5 - 127.5) * 0.65 + 127.5)))
    lengths = small[0] ** 2 + small[1] ** 2
    pixels = []
    for index, value in enumerate(gray.getdata()):
        x, y = index % small[0], index // small[0]
        position = (x * small[0] + y * small[1]) / lengths
        gradient = [a + (b - a) * position for a, b in zip(top, bottom)]
        tinted = _color_blend(gradient, value / 255)
        pixels.append(tuple(round(255 * (0.4 * t + 0.6 * g)) for t, g in zip(tinted, gradient)))
    image = Image.new("RGB", small)
    image.putdata(pixels)
    return image.resize(size, Image.BICUBIC)

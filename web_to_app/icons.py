"""Draw app icons: a picture or letters, on a shape, at any size.

Websites ship icons that look poor in a dock: a 16 px favicon, a logo with no
padding, a dark logo on a transparent background that vanishes on a dark dock.
Rendering every icon the same way (trimmed, centered, on a plate of a chosen
shape and colour) makes them sit well next to the system's own icons.
"""

from __future__ import annotations

import functools
import hashlib
import io
import subprocess

from PIL import Image, ImageChops, ImageDraw, ImageFont

from .store import IconStyle

SIZE = 512
# The plate covers 84% of the canvas, like the Yaru icons around it in the dock.
PLATE = 0.84
SHAPES = ("rounded", "circle", "square", "none")

# Backgrounds offered for letter icons, picked from the name so each app differs.
LETTER_COLORS = ("#3584e4", "#2190a4", "#3a944a", "#c88800", "#ed5b00", "#e62d42", "#d56199", "#9141ac", "#6f8396")
# One-click backgrounds in the editor: white, dark, then the letter colors.
SWATCHES = (
    ("#ffffff", "White"), ("#241f31", "Dark"),
    *zip(LETTER_COLORS, ("Blue", "Teal", "Green", "Yellow", "Orange", "Red", "Pink", "Purple", "Slate"), strict=True),
)


def load_image(data: bytes) -> Image.Image:
    """Decode any common image format, SVG and ICO included, into RGBA."""
    try:
        image = Image.open(io.BytesIO(data))
        if getattr(image, "format", "") == "ICO":
            # Pick the largest picture inside the .ico file.
            sizes = sorted(image.info.get("sizes", []), key=lambda s: s[0] * s[1])
            if sizes:
                image.size = sizes[-1]
        image.load()
        return image.convert("RGBA")
    except Exception:
        pass
    return _load_with_pixbuf(data)


def _load_with_pixbuf(data: bytes) -> Image.Image:
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf

    loader = GdkPixbuf.PixbufLoader()

    def on_size_prepared(loader, width, height):
        # Vector images come in at whatever size they declare; draw them big.
        if max(width, height) < SIZE:
            factor = SIZE / max(width, height, 1)
            loader.set_size(round(width * factor), round(height * factor))

    loader.connect("size-prepared", on_size_prepared)
    try:
        loader.write(data)
        loader.close()
    except Exception as error:
        raise ValueError("This file isn't an image that can be read") from error
    pixbuf = loader.get_pixbuf()
    if pixbuf is None:
        raise ValueError("This file isn't an image that can be read")
    ok, png = pixbuf.save_to_bufferv("png", [], [])
    return Image.open(io.BytesIO(png)).convert("RGBA")


def to_png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG", optimize=False)
    return out.getvalue()


def trim(image: Image.Image) -> Image.Image:
    """Cut away fully transparent borders so padding is the same for every icon."""
    alpha = image.getchannel("A").point(lambda a: 255 if a > 8 else 0)
    box = alpha.getbbox()
    if box is None:
        return image
    return image.crop(box)


def pixels(image: Image.Image) -> list:
    """Every pixel as a tuple (getdata is deprecated in Pillow 12)."""
    flat = getattr(image, "get_flattened_data", None)
    return list(flat() if flat else image.getdata())


def is_opaque(image: Image.Image) -> bool:
    low, _ = image.getchannel("A").getextrema()
    return low >= 250


def _luminance(rgb) -> float:
    def channel(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = rgb[:3]
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def parse_color(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    try:
        return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (255, 255, 255)


def contrast_text(background: str) -> str:
    return "#1e1e1e" if _luminance(parse_color(background)) > 0.45 else "#ffffff"


def suggest_style(image: Image.Image) -> IconStyle:
    """A good starting look for a picture: fill the plate if the picture is
    opaque, otherwise float it on a background it stands out against."""
    if is_opaque(image):
        return IconStyle(source="image", shape="rounded", background="#ffffff", scale=1.0)
    small = trim(image).resize((32, 32))
    solid = [p for p in pixels(small) if p[3] > 128]
    light = solid and sum(_luminance(p) for p in solid) / len(solid) > 0.7
    return IconStyle(source="image", shape="rounded", background="#241f31" if light else "#ffffff", scale=0.68)


def letter_style(name: str) -> IconStyle:
    words = [w for w in "".join(c if c.isalnum() else " " for c in name).split()]
    letters = (words[0][0] if words else "A").upper()
    color = LETTER_COLORS[int(hashlib.md5(name.encode()).hexdigest(), 16) % len(LETTER_COLORS)]
    return IconStyle(source="letter", letter=letters, shape="rounded", background=color, scale=0.7)


@functools.lru_cache(maxsize=16)
def _mask(shape: str, size: int) -> Image.Image:
    """An anti-aliased mask of the plate, drawn at 4x and scaled down."""
    big = size * 4
    mask = Image.new("L", (big, big), 0)
    draw = ImageDraw.Draw(mask)
    if shape == "circle":
        draw.ellipse((0, 0, big - 1, big - 1), fill=255)
    elif shape == "square":
        draw.rounded_rectangle((0, 0, big - 1, big - 1), radius=round(big * 0.06), fill=255)
    else:
        draw.rounded_rectangle((0, 0, big - 1, big - 1), radius=round(big * 0.24), fill=255)
    return mask.resize((size, size), Image.LANCZOS)


@functools.lru_cache(maxsize=1)
def _font_path() -> str | None:
    for pattern in ("Ubuntu Sans:bold", "Cantarell:bold", "sans:bold"):
        try:
            path = subprocess.run(
                ["fc-match", "-f", "%{file}", pattern], capture_output=True, text=True, timeout=5
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None
        if path:
            return path
    return None


def _font(size: int) -> ImageFont.FreeTypeFont:
    path = _font_path()
    if path:
        try:
            font = ImageFont.truetype(path, size)
            try:
                font.set_variation_by_name("Bold")
            except (OSError, ValueError, AttributeError):
                pass
            return font
        except OSError:
            pass
    return ImageFont.load_default(size)


def _draw_letters(letters: str, box: int, color: str) -> Image.Image:
    layer = Image.new("RGBA", (box, box), (0, 0, 0, 0))
    letters = letters.strip()[:3] or "?"
    draw = ImageDraw.Draw(layer)
    # Size the text by its cap height so one letter and three letters both fit.
    font_size = box
    font = _font(font_size)
    left, top, right, bottom = draw.textbbox((0, 0), letters, font=font, anchor="ls")
    width, height = right - left, bottom - top
    fit = min(box * 0.92 / max(width, 1), box * 0.62 / max(height, 1))
    font = _font(max(8, round(font_size * fit)))
    draw.text((box / 2, box / 2), letters, font=font, fill=color, anchor="mm")
    return layer


def _fit(image: Image.Image, box: int) -> Image.Image:
    width, height = image.size
    factor = box / max(width, height)
    new = (max(1, round(width * factor)), max(1, round(height * factor)))
    if factor > 1:
        # Enlarge in two steps: sharp pixels first, then smooth, so tiny
        # favicons stay crisp instead of turning into a blur.
        whole = max(1, int(factor))
        if whole > 1:
            image = image.resize((width * whole, height * whole), Image.NEAREST)
    return image.resize(new, Image.LANCZOS)


def render(style: IconStyle, source: Image.Image | None, size: int = SIZE) -> Image.Image:
    """Draw the icon described by style. source is the picture for image icons."""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    plate = round(size * PLATE)
    offset = (size - plate) // 2
    scale = max(0.2, min(float(style.scale), 1.6))
    inner = max(1, round(plate * scale))

    if style.source == "letter":
        color = style.background if style.shape == "none" else contrast_text(style.background)
        content = _draw_letters(style.letter, inner, color)
    elif source is not None:
        content = _fit(trim(source.convert("RGBA")), inner)
    else:
        content = None

    layer = Image.new("RGBA", (plate, plate), (0, 0, 0, 0))
    if style.shape != "none":
        layer.paste(Image.new("RGBA", (plate, plate), parse_color(style.background) + (255,)))
    if content is not None:
        x = (plate - content.width) // 2
        y = (plate - content.height) // 2
        layer.alpha_composite(content, (max(x, 0), max(y, 0)), (max(-x, 0), max(-y, 0)))
    if style.shape != "none":
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), _mask(style.shape, plate)))
    canvas.alpha_composite(layer, (offset, offset))
    return canvas

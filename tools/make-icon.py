#!/usr/bin/env python3
"""
Genera l'icona di Alan Wake Control Panel.

Disegna una piastrella viola scura con un fascio di torcia caldo che attraversa
una foresta di abeti in controluce, poi esporta un .ico multi-risoluzione
(256..16 px), un'anteprima 256 px e la favicon per la UI. Tutto in Pillow.

Uso:  python tools\\make-icon.py
"""

from __future__ import annotations

import os
import shutil

from PIL import Image, ImageDraw, ImageFilter

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(BASE_DIR, "assets")
WEB = os.path.join(BASE_DIR, "web")
ICO_PATH = os.path.join(ASSETS, "alanwake.ico")
PREVIEW_PATH = os.path.join(ASSETS, "icon-256.png")
FAVICON_PATH = os.path.join(WEB, "favicon.ico")

MASTER = 1024
SIZES = [256, 128, 64, 48, 32, 24, 16]

# Palette coerente con style.css
TOP = (16, 11, 32)
BOTTOM = (43, 28, 78)
BORDER = (167, 139, 250)
GLOW = (183, 148, 246)
BEAM_CORE = (255, 244, 214)
BEAM_EDGE = (251, 191, 36)
MOON = (236, 226, 255)
TREE = (10, 7, 20)


def lerp(a: int, b: int, t: float) -> float:
    return a + (b - a) * t


def vertical_gradient(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    img = Image.new("RGB", (size, size))
    px = img.load()
    for y in range(size):
        t = y / max(1, size - 1)
        c = (round(lerp(top[0], bottom[0], t)), round(lerp(top[1], bottom[1], t)), round(lerp(top[2], bottom[2], t)))
        row = Image.new("RGB", (size, 1), c)
        img.paste(row, (0, y))
    return img


def rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    return mask


def pine(draw: ImageDraw.ImageDraw, cx: float, base_y: float, height: float, width: float, color):
    """Abete stilizzato a tre livelli."""
    tiers = 3
    for i in range(tiers):
        t = i / tiers
        y_bottom = base_y - height * 0.62 * t
        y_top = y_bottom - height * (0.42 - 0.06 * i)
        half = width * (0.62 - 0.16 * t)
        draw.polygon(
            [(cx, y_top), (cx - half, y_bottom), (cx + half, y_bottom)],
            fill=color,
        )
    trunk_w = width * 0.11
    draw.rectangle(
        (cx - trunk_w, base_y - height * 0.16, cx + trunk_w, base_y),
        fill=color,
    )


def build_master() -> Image.Image:
    n = MASTER
    radius = round(n * 0.225)

    tile = vertical_gradient(n, TOP, BOTTOM).convert("RGBA")

    # aloni soffusi di fondo
    aura = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    ad = ImageDraw.Draw(aura)
    ad.ellipse((n * 0.56, n * 0.04, n * 1.08, n * 0.56), fill=GLOW + (120,))
    ad.ellipse((-n * 0.10, n * 0.62, n * 0.48, n * 1.18), fill=(251, 191, 36, 55))
    aura = aura.filter(ImageFilter.GaussianBlur(n * 0.09))
    tile = Image.alpha_composite(tile, aura)

    # luna / sorgente in alto a destra
    moon = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    md = ImageDraw.Draw(moon)
    mx, my, mr = n * 0.76, n * 0.24, n * 0.085
    md.ellipse((mx - mr, my - mr, mx + mr, my + mr), fill=MOON + (245,))
    moon_glow = moon.filter(ImageFilter.GaussianBlur(n * 0.028))
    tile = Image.alpha_composite(tile, moon_glow)
    tile = Image.alpha_composite(tile, moon)

    # fascio di torcia dal basso a sinistra verso l'alto a destra
    beam = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    bd = ImageDraw.Draw(beam)
    ox, oy = n * 0.20, n * 0.80
    bd.polygon(
        [(ox, oy), (n * 0.56, n * 0.05), (n * 0.98, n * 0.16), (n * 0.66, n * 0.90)],
        fill=BEAM_EDGE + (58,),
    )
    inner = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    idraw = ImageDraw.Draw(inner)
    idraw.polygon(
        [(ox, oy), (n * 0.64, n * 0.11), (n * 0.90, n * 0.19), (n * 0.56, n * 0.80)],
        fill=BEAM_CORE + (82,),
    )
    beam = Image.alpha_composite(beam, inner).filter(ImageFilter.GaussianBlur(n * 0.035))
    tile = Image.alpha_composite(tile, beam)

    # terreno e foresta in controluce
    forest = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    fd = ImageDraw.Draw(forest)
    ground_y = n * 0.89
    fd.rectangle((0, ground_y, n, n), fill=TREE)
    trees = [
        (0.11, 0.42, 0.115), (0.26, 0.34, 0.095), (0.40, 0.46, 0.13),
        (0.56, 0.33, 0.10), (0.71, 0.40, 0.12), (0.86, 0.31, 0.10),
        (0.96, 0.38, 0.11),
    ]
    for cx, h, w in trees:
        pine(fd, n * cx, ground_y + n * 0.012, n * h, n * w, TREE + (255,))
    # collina morbida davanti
    fd.ellipse((-n * 0.2, ground_y - n * 0.03, n * 1.2, ground_y + n * 0.28), fill=TREE)
    tile = Image.alpha_composite(tile, forest)

    # torcia stilizzata in basso a sinistra
    torch = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    td = ImageDraw.Draw(torch)
    tx, ty = n * 0.185, n * 0.835
    td.line((tx - n * 0.10, ty + n * 0.10, tx, ty), fill=(226, 214, 255, 235), width=max(8, round(n * 0.035)))
    td.ellipse((tx - n * 0.035, ty - n * 0.035, tx + n * 0.035, ty + n * 0.035), fill=BEAM_CORE + (255,))
    tile = Image.alpha_composite(tile, torch)

    # bordo interno luminoso
    border = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(border)
    inset = round(n * 0.018)
    bdraw.rounded_rectangle(
        (inset, inset, n - 1 - inset, n - 1 - inset),
        radius=round(radius * 0.86),
        outline=BORDER + (95,),
        width=max(2, round(n * 0.011)),
    )
    tile = Image.alpha_composite(tile, border)

    # ritaglio arrotondato e ombra trasparente
    mask = rounded_mask(n, radius)
    out = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    out.paste(tile, (0, 0), mask)
    return out


def main() -> None:
    os.makedirs(ASSETS, exist_ok=True)
    os.makedirs(WEB, exist_ok=True)
    master = build_master()
    master.save(PREVIEW_PATH)
    ico_sizes = [(s, s) for s in SIZES]
    master.save(ICO_PATH, format="ICO", sizes=ico_sizes)
    shutil.copyfile(ICO_PATH, FAVICON_PATH)
    print(f"ICO: {ICO_PATH}")
    print(f"PNG: {PREVIEW_PATH}")
    print(f"FAVICON: {FAVICON_PATH}")


if __name__ == "__main__":
    main()

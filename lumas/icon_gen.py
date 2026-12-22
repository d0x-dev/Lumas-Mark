"""Generates crisp Lumas Mark PNG + multi-resolution ICO icons using Pillow."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


def generate_lumas_icon(out_dir: Path | None = None) -> tuple[Path, Path]:
    base = out_dir or (Path(__file__).resolve().parent.parent / "build")
    base.mkdir(parents=True, exist_ok=True)
    png_path = base / "icon.png"
    ico_path = base / "icon.ico"

    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded dark Lumas tile (#161615 with subtle #343433 rim)
    pad = 24
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=116,
        fill=(22, 22, 21, 255),
        outline=(64, 60, 74, 255),
        width=8,
    )

    # Soft outer cyan-violet glow layer
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    cx, cy = size // 2, size // 2
    gd.ellipse([cx - 148, cy - 148, cx + 148, cy + 148], fill=(99, 102, 241, 130))
    gd.ellipse([cx - 120, cy - 135, cx + 100, cy + 95], fill=(56, 189, 248, 155))
    gd.ellipse([cx - 60, cy - 70, cx + 140, cy + 140], fill=(196, 166, 239, 160))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=36))
    img = Image.alpha_composite(img, glow)

    # Liquid plasma orb body
    orb = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    od = ImageDraw.Draw(orb)
    r = 128
    # Draw smooth radial plasma gradient using concentric circles
    for step in range(r, 0, -2):
        t = step / r
        cr = int(56 + (196 - 56) * (t ** 1.15))
        cg = int(189 + (166 - 189) * (t ** 1.05))
        cb = int(248 + (239 - 248) * (t ** 0.9))
        # Subtle brighter core
        if t < 0.55:
            k = 1.0 - (t / 0.55)
            cr = min(255, int(cr + (238 - cr) * k * 0.72))
            cg = min(255, int(cg + (249 - cg) * k * 0.72))
            cb = min(255, int(cb + (255 - cb) * k * 0.72))
        od.ellipse([cx - step, cy - step, cx + step, cy + step], fill=(cr, cg, cb, 255))

    # Top-left glossy specular highlight
    spec = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sd = ImageDraw.Draw(spec)
    sd.ellipse([cx - 88, cy - 102, cx + 44, cy - 18], fill=(255, 255, 255, 115))
    spec = spec.filter(ImageFilter.GaussianBlur(radius=14))
    orb = Image.alpha_composite(orb, spec)

    # Mask highlight neatly inside circle
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    clipped = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    clipped.paste(orb, (0, 0), mask)
    img = Image.alpha_composite(img, clipped)

    # Center white 5-bar voice wave glyph
    wd = ImageDraw.Draw(img)
    bar_heights = [36, 72, 108, 72, 36]
    bar_w = 14
    gap = 28
    start_x = cx - ((len(bar_heights) - 1) * gap) // 2
    for i, bh in enumerate(bar_heights):
        bx = start_x + i * gap
        wd.rounded_rectangle(
            [bx - bar_w // 2, cy - bh // 2, bx + bar_w // 2, cy + bh // 2],
            radius=bar_w // 2,
            fill=(255, 255, 255, 240),
        )

    # Tiny starlight accent dots
    for deg, dist, dr in [(32, 168, 7), (150, 174, 5), (225, 160, 6), (312, 165, 5)]:
        ang = math.radians(deg)
        px = cx + int(math.cos(ang) * dist)
        py = cy + int(math.sin(ang) * dist)
        wd.ellipse([px - dr, py - dr, px + dr, py + dr], fill=(232, 224, 255, 210))

    img.save(png_path, format="PNG")
    img.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return png_path, ico_path


if __name__ == "__main__":
    p, i = generate_lumas_icon()
    print(f"Generated: {p} and {i}")

"""Generates crisp Apple-styled monochrome Lumas Mark PNG + multi-resolution ICO icons."""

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

    # Pure Apple black rounded tile with brushed silver hairline border
    pad = 24
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=116,
        fill=(10, 10, 12, 255),
        outline=(92, 92, 98, 255),
        width=6,
    )

    # Soft silver outer halo
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    cx, cy = size // 2, size // 2
    gd.ellipse([cx - 146, cy - 146, cx + 146, cy + 146], fill=(160, 160, 166, 95))
    gd.ellipse([cx - 110, cy - 122, cx + 100, cy + 90], fill=(225, 225, 232, 115))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=34))
    img = Image.alpha_composite(img, glow)

    # Liquid monochrome silver-white orb
    orb = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    od = ImageDraw.Draw(orb)
    r = 128
    for step in range(r, 0, -2):
        t = step / r
        v = int(248 - (188 * (t ** 1.35)))
        od.ellipse([cx - step, cy - step, cx + step, cy + step], fill=(v, v, min(255, v + 3), 255))

    # Glossy Apple glass specular sheen
    spec = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sd = ImageDraw.Draw(spec)
    sd.ellipse([cx - 88, cy - 102, cx + 46, cy - 18], fill=(255, 255, 255, 160))
    spec = spec.filter(ImageFilter.GaussianBlur(radius=14))
    orb = Image.alpha_composite(orb, spec)

    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    clipped = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    clipped.paste(orb, (0, 0), mask)
    img = Image.alpha_composite(img, clipped)

    # Crisp dark obsidian 5-bar waveform glyph centered on bright silver orb
    wd = ImageDraw.Draw(img)
    bar_heights = [36, 72, 110, 72, 36]
    bar_w = 14
    gap = 28
    start_x = cx - ((len(bar_heights) - 1) * gap) // 2
    for i, bh in enumerate(bar_heights):
        bx = start_x + i * gap
        wd.rounded_rectangle(
            [bx - bar_w // 2, cy - bh // 2, bx + bar_w // 2, cy + bh // 2],
            radius=bar_w // 2,
            fill=(16, 16, 18, 235),
        )

    # Subtle silver orbital specks
    for deg, dist, dr in [(32, 168, 6), (150, 174, 5), (225, 160, 6), (312, 165, 5)]:
        ang = math.radians(deg)
        px = cx + int(math.cos(ang) * dist)
        py = cy + int(math.sin(ang) * dist)
        wd.ellipse([px - dr, py - dr, px + dr, py + dr], fill=(212, 212, 218, 195))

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

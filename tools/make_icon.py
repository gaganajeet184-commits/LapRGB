"""Generate assets/app.ico (run with the Python 3.13 interpreter)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
SIZE = 256


def make_icon() -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Soft blue glow behind the keyboard panel.
    for radius, alpha in ((38, 18), (30, 28), (22, 38)):
        draw.rounded_rectangle(
            (10 + radius, 50 + radius, SIZE - 10 - radius, SIZE - 50 - radius),
            radius=34,
            fill=(0, 120, 255, alpha),
        )

    # Dark keyboard body.
    draw.rounded_rectangle(
        (14, 54, SIZE - 14, SIZE - 54),
        radius=34,
        fill=(15, 19, 27, 255),
        outline=(58, 70, 92, 255),
        width=4,
    )
    draw.rounded_rectangle(
        (20, 60, SIZE - 20, SIZE - 60),
        radius=28,
        outline=(30, 38, 52, 255),
        width=2,
    )

    key_w, key_h = 30, 30
    gap = 8
    start_x, start_y = 40, 78
    row_colors = [
        [(40, 46, 62), (40, 46, 62), (0, 120, 255), (40, 46, 62), (40, 46, 62)],
        [(255, 70, 40), (255, 180, 0), (0, 230, 120), (0, 160, 255), (170, 70, 255)],
        [(40, 46, 62), (40, 46, 62), (0, 120, 255), (40, 46, 62), (40, 46, 62)],
    ]
    for row in range(3):
        for col in range(5):
            x = start_x + col * (key_w + gap)
            y = start_y + row * (key_h + gap)
            fill = (*row_colors[row][col], 255)
            draw.rounded_rectangle(
                (x, y, x + key_w, y + key_h),
                radius=6,
                fill=fill,
                outline=(70, 84, 108, 255),
                width=1,
            )

    # Space bar.
    draw.rounded_rectangle(
        (66, 178, SIZE - 66, SIZE - 66),
        radius=7,
        fill=(0, 120, 255, 255),
        outline=(90, 190, 255, 255),
        width=1,
    )
    return img


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    icon = make_icon()
    ico_path = ASSETS / "app.ico"
    icon.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    preview = ASSETS / "app_icon_preview.png"
    icon.save(preview, format="PNG")
    print(f"Wrote {ico_path}")
    print(f"Wrote {preview}")


if __name__ == "__main__":
    main()

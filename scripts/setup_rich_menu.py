"""
Create and attach a 2x3 LINE Rich Menu for the Expense Tracker bot.

Buttons:
  Row 1: วันนี้      | สัปดาห์นี้   | เดือนนี้
  Row 2: ยอดคงเหลือ  | ล่าสุด      | งบประมาณ

Usage:
  .venv\\Scripts\\python.exe scripts/setup_rich_menu.py
  .venv\\Scripts\\python.exe scripts/setup_rich_menu.py --image-only
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402

IMAGE_WIDTH = 2500
IMAGE_HEIGHT = 1686
OUT_PATH = ROOT / "scripts" / "rich_menu.png"

BUTTONS = [
    ("วันนี้", "วันนี้", "#1DB446"),
    ("สัปดาห์นี้", "สัปดาห์นี้", "#00A352"),
    ("เดือนนี้", "เดือนนี้", "#008B5E"),
    ("ยอดคงเหลือ", "ยอดคงเหลือ", "#1976D2"),
    ("ล่าสุด", "ล่าสุด", "#546E7A"),
    ("งบประมาณ", "งบประมาณ", "#F57C00"),
]


def _find_thai_font(size: int):
    from PIL import ImageFont

    candidates = [
        r"C:\Windows\Fonts\leelawad.ttf",
        r"C:\Windows\Fonts\LeelawUI.ttf",
        r"C:\Windows\Fonts\tahoma.ttf",
        r"C:\Windows\Fonts\THSarabunNew.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansThai-Bold.ttf",
        "/usr/share/fonts/truetype/thai/Waree-Bold.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def generate_rich_menu_image(out_path: Path = OUT_PATH) -> Path:
    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError(
            "Pillow is required to render Thai text on the Rich Menu image. "
            "Install it with: pip install pillow"
        ) from exc

    img = Image.new("RGB", (IMAGE_WIDTH, IMAGE_HEIGHT), "#FFFFFF")
    draw = ImageDraw.Draw(img)
    font = _find_thai_font(size=96)

    cols, rows = 3, 2
    cell_w = IMAGE_WIDTH // cols
    cell_h = IMAGE_HEIGHT // rows
    pad = 24

    for idx, (label, _text, color) in enumerate(BUTTONS):
        r = idx // cols
        c = idx % cols
        x1 = c * cell_w + pad
        y1 = r * cell_h + pad
        x2 = (c + 1) * cell_w - pad
        y2 = (r + 1) * cell_h - pad
        draw.rounded_rectangle([x1, y1, x2, y2], radius=48, fill=color)

        bbox = draw.textbbox((0, 0), label, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        tx = x1 + (x2 - x1 - tw) / 2
        ty = y1 + (y2 - y1 - th) / 2 - bbox[1]
        draw.text((tx, ty), label, fill="#FFFFFF", font=font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")
    return out_path


def build_rich_menu_payload() -> dict:
    cols, rows = 3, 2
    cell_w = IMAGE_WIDTH // cols
    cell_h = IMAGE_HEIGHT // rows
    areas = []
    for idx, (_label, text, _color) in enumerate(BUTTONS):
        r = idx // cols
        c = idx % cols
        areas.append(
            {
                "bounds": {
                    "x": c * cell_w,
                    "y": r * cell_h,
                    "width": cell_w if c < cols - 1 else IMAGE_WIDTH - c * cell_w,
                    "height": cell_h if r < rows - 1 else IMAGE_HEIGHT - r * cell_h,
                },
                "action": {"type": "message", "text": text},
            }
        )
    return {
        "size": {"width": IMAGE_WIDTH, "height": IMAGE_HEIGHT},
        "selected": True,
        "name": "Expense Bot Rich Menu",
        "chatBarText": "เมนูสรุปยอด",
        "areas": areas,
    }


def upload_rich_menu(image_path: Path) -> str:
    import httpx

    token = get_settings().line_channel_access_token.strip()
    if not token:
        raise RuntimeError("LINE_CHANNEL_ACCESS_TOKEN is not configured in .env")

    headers = {"Authorization": f"Bearer {token}"}
    with httpx.Client(timeout=30.0) as client:
        create_res = client.post(
            "https://api.line.me/v2/bot/richmenu",
            headers={**headers, "Content-Type": "application/json"},
            json=build_rich_menu_payload(),
        )
        if not create_res.is_success:
            raise RuntimeError(f"LINE create richmenu failed ({create_res.status_code}): {create_res.text}")
        rich_menu_id = create_res.json()["richMenuId"]

        img_res = client.post(
            f"https://api-data.line.me/v2/bot/richmenu/{rich_menu_id}/content",
            headers={**headers, "Content-Type": "image/png"},
            content=image_path.read_bytes(),
        )
        if not img_res.is_success:
            raise RuntimeError(f"LINE upload richmenu image failed ({img_res.status_code}): {img_res.text}")

        default_res = client.post(
            f"https://api.line.me/v2/bot/user/all/richmenu/{rich_menu_id}",
            headers=headers,
        )
        if not default_res.is_success:
            raise RuntimeError(f"LINE set default richmenu failed ({default_res.status_code}): {default_res.text}")

    return rich_menu_id


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate and upload LINE Rich Menu")
    parser.add_argument("--image-only", action="store_true", help="Only generate scripts/rich_menu.png")
    parser.add_argument("--image", type=Path, default=OUT_PATH, help="Path to PNG image (2500x1686)")
    args = parser.parse_args()

    if args.image_only or not args.image.exists():
        path = generate_rich_menu_image(args.image)
        print(f"Generated Rich Menu image: {path}")
        if args.image_only:
            return

    rich_menu_id = upload_rich_menu(args.image)
    print(f"Uploaded and set default Rich Menu: {rich_menu_id}")


if __name__ == "__main__":
    main()

"""Draw fictional sample 'photos' of a parking lot (illustrations, labelled SAMPLE).

Used for the seed data, the tests and the demo video so no real property is shown.
"""
import io
import random
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def _font(size):
    for p in ("/usr/share/fonts/opentype/inter/Inter-SemiBold.otf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_photo(label: str, kind: str, seed: int = 1, w: int = 800, h: int = 600) -> bytes:
    rnd = random.Random(seed)
    sky = (196, 206, 218) if kind == "before" else (170, 190, 212)
    img = Image.new("RGB", (w, h), sky)
    d = ImageDraw.Draw(img)
    # building in the back
    d.rectangle([60, 90, w - 60, 250], fill=(150, 120, 105))
    d.rectangle([60, 80, w - 60, 98], fill=(235, 238, 242))  # snow on roof
    for x in range(100, w - 100, 90):
        d.rectangle([x, 130, x + 50, 190], fill=(70, 90, 110))
    d.rectangle([w // 2 - 45, 170, w // 2 + 45, 250], fill=(60, 70, 80))  # entrance
    # lot surface (perspective trapezoid)
    lot = [(0, h), (w, h), (w - 40, 260), (40, 260)]
    if kind == "before":
        d.polygon(lot, fill=(236, 239, 244))
        for _ in range(9):  # tire tracks in snow
            x = rnd.randint(80, w - 80)
            d.line([(x, h), (x + rnd.randint(-120, 120), 262)], fill=(205, 210, 218), width=rnd.randint(6, 12))
    else:
        d.polygon(lot, fill=(78, 82, 88))
        for i in range(-4, 5):  # parking lines
            d.line([(w // 2 + i * 120, h), (w // 2 + i * 70, 262)], fill=(228, 228, 200), width=5)
        for _ in range(900):  # salt
            x, y = rnd.randint(30, w - 30), rnd.randint(265, h - 2)
            d.point((x, y), fill=(222, 222, 226))
        # windrows / piles at the edges
        d.polygon([(0, h), (0, 300), (90, 270), (150, h)], fill=(238, 240, 245))
        d.polygon([(w, h), (w, 300), (w - 90, 270), (w - 150, h)], fill=(238, 240, 245))
        # cleared walkway to the entrance
        d.polygon([(w // 2 - 40, 262), (w // 2 + 40, 262), (w // 2 + 60, 300), (w // 2 - 60, 300)], fill=(120, 122, 126))
    img = img.filter(ImageFilter.GaussianBlur(0.6))
    d = ImageDraw.Draw(img)
    f = _font(22)
    tag = f"SAMPLE {'BEFORE' if kind == 'before' else 'AFTER'} - fictional site"
    d.rounded_rectangle([14, 14, 30 + d.textlength(tag, font=f), 52], radius=8, fill=(0, 0, 0))
    d.text((22, 20), tag, font=f, fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


if __name__ == "__main__":
    import sys
    from pathlib import Path
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "sample-data")
    out.mkdir(parents=True, exist_ok=True)
    (out / "maple-court-before.png").write_bytes(make_photo("Maple Court", "before", 101))
    (out / "maple-court-after.png").write_bytes(make_photo("Maple Court", "after", 102))
    print("wrote", out)

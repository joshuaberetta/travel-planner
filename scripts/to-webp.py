"""Convert the PNG screenshots in one folder to WebP in another (share.png stays PNG, 1200x630).

python3 scripts/to-webp.py  (needs Pillow) /tmp/shots site/img
"""

import sys
from pathlib import Path

from PIL import Image

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
for png in sorted(src.glob("*.png")):
    image = Image.open(png).convert("RGB")
    if png.stem == "share":
        small = image.resize((1200, 630), Image.LANCZOS)
        small.save(dst / "share.png", optimize=True)
    else:
        image.save(dst / f"{png.stem}.webp", quality=82, method=6)
    print(png.stem, image.size)

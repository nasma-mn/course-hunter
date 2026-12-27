"""Writes the slide files. {{name height [flip]}} in a slide becomes that character."""

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "skill" / "course-hunter" / "scripts"))

from characters import place  # noqa: E402

OUT = Path(sys.argv[1]) / "project"

(OUT / "slides").mkdir(parents=True, exist_ok=True)
for name in ("deck.json", "deck.css"):
    (OUT / name).write_text((HERE / "deck" / name).read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
for slide in sorted((HERE / "deck").glob("*.html")):
    text = re.sub(r"\{\{(\w+) (\d+)( flip)?\}\}", lambda m: place(m[1], int(m[2]), bool(m[3])), slide.read_text(encoding="utf-8"))
    (OUT / "slides" / slide.name).write_text(text, encoding="utf-8", newline="\n")
print("built", len(list((OUT / "slides").iterdir())), "slides")

#!/usr/bin/env python3
"""Cut the Empire Group skyline out of marketing's Sales Kit timeline (owner 25 Nov, marketing review p2: "Sales
kit.svg เอาไฟล์นี้มาทำโมชั่นให้สวย ... ค่อยไล่ทีละโครงการเป็นโมชั่นแบบเฟด ไปจนครบทุกโครงการ").

    python scripts/cut_saleskit_skyline.py [--sources DIR]

The svg is a Canva export (34 MB): each building of the skyline is an embedded PNG drawn through a luminance mask
(its own small PNG) and a clip rectangle. Each one is cut out here exactly as the svg draws it -- the body's pixels,
alpha = the mask's luminance x the clip -- at its own native size, trimmed to what is visible, and written beside the
svg as `timeline/skyline/<name>.png` with `skyline.json` (where each piece sits, in the svg's viewBox units, and the
sha256 of the svg it came from). The story recipes (stories/recipes/developer_skyline.json) take these PNGs as their
sources, pinned by sha256, and do the crops and the inpainting that keep the people out; nothing here changes a pixel.

Not taken: the title, the four number boxes (its 5,400 units disagrees with the deck's approved 6,000+, and its
430,000 sq.m is in no approved data), the names and dates drawn as paths (the screen writes the catalogue's own
words), the ten award plaques (the developer story has its own awards picture).

Untrusted input: read with regex and PIL only; the svg is pinned by sha256 and refused if it changed.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SVG = "marketing_1125/timeline/sales_kit.svg"
SVG_SHA256 = "3908354b8a423eb106ee1adb480e3d4a374b07be1af93ecdd0225dfe0ae0da61"
OUT = "marketing_1125/timeline/skyline"
# the skyline's pictures in the svg's own drawing order (back to front), named by the leader line that points at
# each (the kit's labels are drawn as paths); the Sunset Boulevard picture holds both towers, I left and II right
NAMES = ("hyde_park_1", "pattaya_heights", "hyde_park_2", "park_lane_jomtien", "sunset_boulevard", "view",
         "paradise_park", "art_on_the_hill", "the_vision", "amazon_residence", "the_orient", "city_center",
         "embassy", "the_empire_tower", "embassy_life")
PLAQUES = ((1013, 1800), (1600, 1600))       # the award plaques' native sizes: not part of the skyline

_NUM = r"(-?[\d.]+)"
_MAT = r'transform="matrix\(' + r",\s*".join([_NUM] * 6) + r'\)"'
_IMG = r'<image x="0" y="0" width="(\d+)" xlink:href="data:image/png;base64,([^"]+)" height="(\d+)"'


def cut(svg_text: str) -> list[dict]:
    from PIL import Image, ImageChops

    t = re.sub(r"<metadata.*?</metadata>", "", svg_text, flags=re.S)
    end = t.index("</defs>")
    defs, body = t[:end], t[end:]
    masks = {}
    for m in re.finditer(r'<mask maskUnits="userSpaceOnUse" id="([0-9a-f]+)"><g filter="url\(#[0-9a-f]+\)">'
                         r'<g filter="url\(#[0-9a-f]+\)" ' + _MAT + ">" + _IMG, defs):
        masks[m.group(1)] = ([float(m.group(k)) for k in range(2, 8)], m.group(9))
    clips = {}
    for m in re.finditer(r'<clipPath id="([0-9a-f]+)"><path d="([^"]+)"', defs):
        nums = [float(v) for v in re.findall(r"-?[\d.]+", m.group(2))]
        clips[m.group(1)] = (min(nums[0::2]), min(nums[1::2]), max(nums[0::2]), max(nums[1::2]))
    pieces = []
    pat = re.compile(r'(?:<g clip-path="url\(#([0-9a-f]+)\)">)?<g mask="url\(#([0-9a-f]+)\)"><g ' + _MAT + ">" + _IMG)
    for m in pat.finditer(body):
        cid, mid = m.group(1), m.group(2)
        a, b, c, d, e, f = [float(m.group(k)) for k in range(3, 9)]
        w, h = int(m.group(9)), int(m.group(11))
        if (w, h) in PLAQUES:
            continue
        if b or c:
            raise SystemExit("a skyline picture is rotated or skewed: not the svg this was written for")
        mat, mask_b64 = masks[mid]
        if mat != [a, b, c, d, e, f]:
            raise SystemExit("a mask does not sit on its picture: not the svg this was written for")
        image = Image.open(io.BytesIO(base64.b64decode(m.group(10)))).convert("RGBA")
        mask = Image.open(io.BytesIO(base64.b64decode(mask_b64))).convert("L")
        if mask.size != image.size:
            mask = mask.resize(image.size, Image.LANCZOS)
        alpha = ImageChops.multiply(image.split()[3], mask)
        if cid:
            x0, y0, x1, y1 = clips[cid]
            box = (max(0, int((x0 - e) / a)), max(0, int((y0 - f) / d)),
                   min(w, int(round((x1 - e) / a + 0.5))), min(h, int(round((y1 - f) / d + 0.5))))
            clip = Image.new("L", (w, h), 0)
            clip.paste(255, box)
            alpha = ImageChops.multiply(alpha, clip)
        image.putalpha(alpha)
        bb = alpha.point(lambda v: 255 if v > 8 else 0).getbbox()
        pieces.append({"image": image.crop(bb), "scale": [a, d],
                       "box": [round(e + bb[0] * a, 2), round(f + bb[1] * d, 2),
                               round(e + bb[2] * a, 2), round(f + bb[3] * d, 2)]})
    if len(pieces) != len(NAMES):
        raise SystemExit("%d skyline pictures, expected %d: not the svg this was written for" % (len(pieces), len(NAMES)))
    return pieces


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--sources", type=Path, default=ROOT / ".tmp" / "story-sources")
    args = ap.parse_args(argv)
    raw = (args.sources / SVG).read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != SVG_SHA256:
        print("refused: %s is not the svg marketing sent (sha256 %s)" % (SVG, sha), file=sys.stderr)
        return 1
    out = args.sources / OUT
    out.mkdir(parents=True, exist_ok=True)
    index = {"svg": SVG, "svg_sha256": sha, "units": "the svg's viewBox (1360.5 x 850.5)", "pieces": []}
    for z, (name, piece) in enumerate(zip(NAMES, cut(raw.decode("utf-8")))):
        buf = io.BytesIO()
        piece["image"].save(buf, "PNG", optimize=True)
        data = buf.getvalue()
        (out / (name + ".png")).write_bytes(data)
        index["pieces"].append({"name": name, "file": name + ".png", "z": z, "size": list(piece["image"].size),
                                "px_per_unit": round(1 / piece["scale"][0], 4), "box": piece["box"],
                                "sha256": hashlib.sha256(data).hexdigest()})
        print("%-18s %4dx%-4d box %s" % (name, *piece["image"].size, piece["box"]))
    (out / "skyline.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    print("wrote %d pieces to %s" % (len(NAMES), out))
    return 0


if __name__ == "__main__":
    sys.exit(main())

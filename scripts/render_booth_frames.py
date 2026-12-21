#!/usr/bin/env python3
"""
The scan booth's souvenir frames (app/booth_photos.py): three overlays, drawn as
SVG, rendered to transparent PNGs by Chromium, pinned in frames.json.

    python scripts/render_booth_frames.py              # data/booth/frames/ + previews in .tmp/booth-frames/
    python scripts/render_booth_frames.py --no-preview

Owner, 27 Nov 2026: "อาจจะมีกรอบรูปให้เลือกได้" -- and the same day, the booth must
look like the same product as the event's check-in kiosk ("ธีมเดียวกัน"). So the
frames wear the kiosk's look (embassy-world-agent-preview, kiosk.html +
assets/css/kiosk.css; its fonts and pictures are copied to client/assets/booth-theme/):
the deep space-blue sky, the earth rising at the foot of it, thin ice lines with a
blue glow, and Jost, letter-spaced like the kiosk's eyebrow. No logo, nobody's face.

    mount  a gallery mount: the night-sky mat, the glowing edge of its cut, a caption below
    view   what Emma's camera saw: full bleed, the kiosk's scan brackets, the date stamped like a camera's
    medal  a commemorative medal: a round window, the legends on its glass rim

The words are the three the brief allows: "Embassy World", "I met Emma" and the
date -- which is NOT in these PNGs: booth_photos.compose draws it per photo, from
the spec in frames.json (the photo's own day, never an event date written here),
in the font frames.json pins (Jost, copied next to the frames: the booth kit
carries data/booth/frames/ and nothing of the kiosk).
The window and the date spec below are the one source for both the SVG and
compose: change a number here, render, and both follow. The windows are the
photo's own place: compose pastes the photo there, the booth's live preview puts
the camera there (tests/test_booth_photo_step.py pins the medal's), and nothing
but view's shading and brackets is drawn over one.

Rendering again = new sha256 pins in frames.json (a frame whose bytes are not the
pinned ones is left out by booth_photos.frames()).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import math
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OUT = ROOT / "data" / "booth" / "frames"
PREVIEW = ROOT / ".tmp" / "booth-frames"
THEME = ROOT / "client" / "assets" / "booth-theme"
FONT_SRC = THEME / "fonts" / "Jost-var.woff2"
FONT = "Jost-var.woff2"
FONT_LICENSE = "SIL Open Font License 1.1 (Jost)"
#: Poppins, the kiosk's body face: declared and checked, for a line that is body text
#: (the frames carry none today -- their words are a title and a legend: Jost).
POPPINS = {300: "Poppins-Light.woff2", 400: "Poppins-Regular.woff2", 500: "Poppins-Medium.woff2"}
EARTH = THEME / "img" / "earth.jpg"
#: earth.jpg is 1400 x 847; the top of its limb (the bright edge) is at y 328 over x 700 (measured,
#: 27 Nov), and the limb is a circle of radius ~1265 px in the picture's own pixels.
EARTH_SIZE = (1400, 847)
EARTH_APEX = 328

W, H = 1080, 1350           # 4:5, the photo's own shape on paper and on a portrait screen

# The check-in kiosk's tokens (kiosk.css :root): --space, --glow, --ice, --text; --muted = text at .7.
SPACE = "#02050D"
GLOW = "#6FC3FF"
ICE = "#CFEAFF"
TEXT = "#F3F6FB"
MUTED = 0.7

DISPLAY = "BoothJost"
BODY = "BoothPoppins"


def _text(x, y, words, size, weight=400, *, anchor="start", tracking=0.0, fill=TEXT, opacity=1.0,
          family=DISPLAY) -> str:
    return ('<text x="%s" y="%s" text-anchor="%s" fill="%s" fill-opacity="%s" style="font-family:%s;'
            'font-size:%spx;font-weight:%d;letter-spacing:%sem">%s</text>'
            % (x, y, anchor, fill, opacity, family, size, weight, tracking, words))


def _sky_defs() -> str:
    """The kiosk's sky as SVG paint: #sky (its .scene__bg), #vignette (.scene__vignette),
    #fadegrad (the mask .scene__earth fades its top with), #halo (the blur of a glow)."""
    # radial-gradient(130% 85% at 50% 0%, #0B1834 0%, #050B1C 45%, #02050D 100%)
    sky = ('<radialGradient id="sky" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="1" '
           'gradientTransform="matrix(%.1f 0 0 %.1f %d 0)">'
           '<stop offset="0" stop-color="#0B1834"/><stop offset=".45" stop-color="#050B1C"/>'
           '<stop offset="1" stop-color="%s"/></radialGradient>' % (1.30 * W, 0.85 * H, W // 2, SPACE))
    # radial-gradient(ellipse 90% 80% at 50% 42%, rgba(2,5,13,0) 50%, rgba(2,5,13,.65) 100%)
    vignette = ('<radialGradient id="vignette" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="1" '
                'gradientTransform="matrix(%.1f 0 0 %.1f %d %.1f)">'
                '<stop offset=".5" stop-color="%s" stop-opacity="0"/>'
                '<stop offset="1" stop-color="%s" stop-opacity=".65"/></radialGradient>'
                % (0.90 * W, 0.80 * H, W // 2, 0.42 * H, SPACE, SPACE))
    # mask-image: linear-gradient(180deg, transparent 22%, #000 38%)
    fade = ('<linearGradient id="fadegrad" x1="0" y1="0" x2="0" y2="1">'
            '<stop offset=".22" stop-color="#000"/><stop offset=".38" stop-color="#fff"/></linearGradient>')
    halo = ('<filter id="halo" x="-50%" y="-50%" width="200%" height="200%" color-interpolation-filters="sRGB">'
            '<feGaussianBlur stdDeviation="9"/></filter>')
    return sky + vignette + fade + halo


def _earth(apex_y: float, width: float, opacity: float, href: str) -> str:
    """The earth rising from the foot of the frame, centred, its limb's top at `apex_y`."""
    scale = width / EARTH_SIZE[0]
    w, h = width, EARTH_SIZE[1] * scale
    x, y = (W - w) / 2, apex_y - EARTH_APEX * scale
    return ('<mask id="earthmask" maskUnits="userSpaceOnUse" x="%.1f" y="%.1f" width="%.1f" height="%.1f">'
            '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="url(#fadegrad)"/></mask>'
            '<image href="%s" x="%.1f" y="%.1f" width="%.1f" height="%.1f" preserveAspectRatio="none" '
            'opacity="%s" mask="url(#earthmask)"/>'
            % (x, y, w, h, x, y, w, h, href, x, y, w, h, opacity))


def _glow_line(shape: str, width: float, *, clip: str | None = None, halo_width: float = 7,
               halo_opacity: float = .55) -> str:
    """The kiosk's glowing line (its scan frame: `0 0 0 2px` ice, `0 0 40px` glow): a blurred glow
    stroke under a crisp ice one. `shape` is an SVG element missing its paint, e.g. '<circle ... '.
    `clip` keeps the glow on the mat, off the photo."""
    glow = '%s fill="none" stroke="%s" stroke-width="%s" stroke-opacity="%s" filter="url(#halo)"/>' % (
        shape, GLOW, halo_width, halo_opacity)
    if clip:
        glow = '<g clip-path="url(#%s)">%s</g>' % (clip, glow)
    return glow + '%s fill="none" stroke="%s" stroke-width="%s" stroke-opacity=".92"/>' % (shape, ICE, width)


def _night_mat(hole: str, earth_href: str, apex_y: float, earth_width: float, earth_opacity: float) -> str:
    """The mat: the kiosk's sky, the earth rising at its foot, the vignette -- all with the window cut out."""
    mat = "M0 0H%dV%dH0Z %s" % (W, H, hole)
    return ''.join((
        '<clipPath id="mat"><path clip-rule="evenodd" d="%s"/></clipPath>' % mat,
        '<g clip-path="url(#mat)">',
        '<rect width="%d" height="%d" fill="url(#sky)"/>' % (W, H),
        _earth(apex_y, earth_width, earth_opacity, earth_href),
        '<rect width="%d" height="%d" fill="url(#vignette)"/>' % (W, H),
        '</g>',
    ))


# -- mount -----------------------------------------------------------------------------
MOUNT_WINDOW = (60, 60, 960, 1000)
#: The foot of the mount: the eyebrow on the left, the date on the right, the earth rising between them.
MOUNT_FOOT = 1284
MOUNT_DATE = {"x": 1020, "y": MOUNT_FOOT, "anchor": "rs", "size": 26, "weight": 400,
              "tracking": 0.24, "color": ICE, "format": "long", "case": "upper"}


def mount_svg(earth_href: str) -> str:
    x, y, w, h = MOUNT_WINDOW
    return "".join((
        "<defs>%s</defs>" % _sky_defs(),
        _night_mat("M%d %dV%dH%dV%dZ" % (x, y, y + h, x + w, y), earth_href,
                   apex_y=1318, earth_width=1560, earth_opacity=.95),
        # the cut edge of the mat: an ice line on the mat side of the window, its glow kept off the photo
        _glow_line('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f"' % (x - 1.5, y - 1.5, w + 3, h + 3),
                   3, clip="mat"),
        # the caption, left on the window's edge, the kiosk's title then its eyebrow
        _text(x - 2, 1190, "I MET EMMA", 92, 400, tracking=0.06),
        _text(x, MOUNT_FOOT, "EMBASSY WORLD", 26, 400, tracking=0.34, opacity=MUTED),
    ))


# -- Emma's view ---------------------------------------------------------------------------
VIEW_WINDOW = (0, 0, W, H)
#: Baseline above the bottom brackets (their arms start at y 1222): the corners frame the picture, not the words.
VIEW_DATE = {"x": 1000, "y": 1194, "anchor": "rs", "size": 28, "weight": 400,
             "tracking": 0.2, "color": ICE, "format": "dots"}
INSET, ARM, CORNER = 44, 84, 22


def view_svg(earth_href: str) -> str:
    a, b, r = INSET, ARM + INSET, CORNER
    # the kiosk's scan frame and its scan icon: corner brackets with rounded corners
    brackets = " ".join((
        "M%d %d V%d Q%d %d %d %d H%d" % (a, b, a + r, a, a, a + r, a, b),                                # top left
        "M%d %d H%d Q%d %d %d %d V%d" % (W - b, a, W - a - r, W - a, a, W - a, a + r, b),                # top right
        "M%d %d V%d Q%d %d %d %d H%d" % (a, H - b, H - a - r, a, H - a, a + r, H - a, b),                # bottom left
        "M%d %d V%d Q%d %d %d %d H%d" % (W - a, H - b, H - a - r, W - a, H - a, W - a - r, H - a, W - b),  # bottom right
    ))
    return "".join((
        '<defs>%s'
        # the kiosk's camera screen: its top bar (rgba(2,5,13,.7) to nothing) and its foot (.85)
        '<linearGradient id="top" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="%s" stop-opacity=".7"/>'
        '<stop offset=".5" stop-color="%s" stop-opacity=".28"/>'
        '<stop offset="1" stop-color="%s" stop-opacity="0"/></linearGradient>'
        '<linearGradient id="bottom" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="%s" stop-opacity="0"/>'
        '<stop offset=".45" stop-color="%s" stop-opacity=".42"/>'
        '<stop offset=".75" stop-color="%s" stop-opacity=".72"/>'
        '<stop offset="1" stop-color="%s" stop-opacity=".88"/></linearGradient>'
        '</defs>' % ((_sky_defs(),) + (SPACE,) * 7),
        # just enough night at the top and bottom for light type on any photo; the face stays clear
        '<rect x="0" y="0" width="%d" height="260" fill="url(#top)"/>' % W,
        '<rect x="0" y="%d" width="%d" height="%d" fill="url(#bottom)"/>' % (H - 470, W, 470),
        _glow_line('<path d="%s" stroke-linecap="round" stroke-linejoin="round"' % brackets, 3,
                   halo_width=6, halo_opacity=.6),
        _text(84, 112, "EMBASSY WORLD", 26, 400, tracking=0.34, opacity=.86),
        _text(78, VIEW_DATE["y"], "I MET EMMA", 84, 400, tracking=0.06),
    ))


# -- medal -------------------------------------------------------------------------------
CX, CY, R = 540, 600, 420                  # the round window
RIM_IN, RIM_OUT = R + 1.5, 505             # the two rims of the legend band
TOP_BASE, BOTTOM_BASE = 452, 474           # baselines: the top legend grows out, the bottom one in
LEGEND = 30
LEGEND_TRACK = 0.34
MEDAL_WINDOW = (CX - R, CY - R, 2 * R, 2 * R)
MEDAL_DATE = {"x": CX, "y": 1212, "anchor": "ms", "size": 28, "weight": 400,
              "tracking": 0.24, "color": ICE, "format": "long", "case": "upper"}


def medal_svg(earth_href: str) -> str:
    # letter-spacing follows the last letter too: centre the letters, not the letters + one space
    nudge = LEGEND * LEGEND_TRACK / 2

    def legend(path_id, radius, words):
        return ('<text fill="%s" style="font-family:%s;font-size:%dpx;font-weight:400;letter-spacing:%sem">'
                '<textPath href="#%s" startOffset="%.1f" text-anchor="middle">%s</textPath></text>'
                % (ICE, DISPLAY, LEGEND, LEGEND_TRACK, path_id, math.pi * radius / 2 + nudge, words))

    def ring(r_in, r_out):
        return ("M%d %.1f A%.1f %.1f 0 1 0 %d %.1f A%.1f %.1f 0 1 0 %d %.1fZ "
                "M%d %.1f A%.1f %.1f 0 1 1 %d %.1f A%.1f %.1f 0 1 1 %d %.1fZ"
                % (CX, CY - r_out, r_out, r_out, CX, CY + r_out, r_out, r_out, CX, CY - r_out,
                   CX, CY - r_in, r_in, r_in, CX, CY + r_in, r_in, r_in, CX, CY - r_in))

    hole = "M%d %d A%d %d 0 1 0 %d %d A%d %d 0 1 0 %d %dZ" % (CX, CY - R, R, R, CX, CY + R, R, R, CX, CY - R)
    return "".join((
        '<defs>%s' % _sky_defs(),
        # the kiosk's glass (linear-gradient(180deg, rgba(255,255,255,.12), rgba(255,255,255,.04)))
        '<linearGradient id="glass" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#fff" stop-opacity=".11"/>'
        '<stop offset="1" stop-color="#fff" stop-opacity=".03"/></linearGradient>',
        # the top legend runs clockwise over the top; the bottom one left to right under it, upright
        '<path id="over" d="M%d %d A%d %d 0 0 1 %d %d" fill="none"/>'
        % (CX - TOP_BASE, CY, TOP_BASE, TOP_BASE, CX + TOP_BASE, CY),
        '<path id="under" d="M%d %d A%d %d 0 0 0 %d %d" fill="none"/></defs>'
        % (CX - BOTTOM_BASE, CY, BOTTOM_BASE, BOTTOM_BASE, CX + BOTTOM_BASE, CY),
        _night_mat(hole, earth_href, apex_y=1318, earth_width=1560, earth_opacity=.95),
        # the legend band: a ring of the kiosk's glass between two glowing rims
        '<path fill="url(#glass)" fill-rule="evenodd" d="%s"/>' % ring(RIM_IN, RIM_OUT),
        _glow_line('<circle cx="%d" cy="%d" r="%s"' % (CX, CY, RIM_IN), 2, clip="mat"),
        _glow_line('<circle cx="%d" cy="%d" r="%s"' % (CX, CY, RIM_OUT), 2),
        legend("over", TOP_BASE, "EMBASSY WORLD"),
        legend("under", BOTTOM_BASE, "I MET EMMA"),
    ))


FRAMES = (
    {"id": "mount", "label_en": "Night sky", "label_th": "ขอบท้องฟ้ายามค่ำ",
     "window": MOUNT_WINDOW, "date": MOUNT_DATE, "background": SPACE, "svg": mount_svg},
    {"id": "view", "label_en": "Emma's view", "label_th": "มุมมองของ Emma",
     "window": VIEW_WINDOW, "date": VIEW_DATE, "background": SPACE, "svg": view_svg},
    {"id": "medal", "label_en": "Round", "label_th": "วงกลม",
     "window": MEDAL_WINDOW, "date": MEDAL_DATE, "background": SPACE, "svg": medal_svg},
)

PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
@font-face { font-family: "BoothJost"; src: url("%(jost)s") format("woff2"); font-weight: 100 900; font-display: block; }
@font-face { font-family: "BoothPoppins"; src: url("%(p300)s") format("woff2"); font-weight: 300; font-display: block; }
@font-face { font-family: "BoothPoppins"; src: url("%(p400)s") format("woff2"); font-weight: 400; font-display: block; }
@font-face { font-family: "BoothPoppins"; src: url("%(p500)s") format("woff2"); font-weight: 500; font-display: block; }
html, body { margin: 0; padding: 0; background: transparent; }
svg { display: block; }
text { font-family: "BoothJost"; font-kerning: normal; }
</style></head><body>
<svg xmlns="http://www.w3.org/2000/svg" width="%(w)d" height="%(h)d" viewBox="0 0 %(w)d %(h)d">%(svg)s</svg>
</body></html>"""

#: Every face the page declares must be the real file, loaded -- never a fallback face in a pinned PNG --
#: and every picture decoded before the screenshot.
READY = """async () => {
    await Promise.all(['400 40px BoothJost', '300 40px BoothPoppins', '400 40px BoothPoppins',
                       '500 40px BoothPoppins'].map(f => document.fonts.load(f)));
    await document.fonts.ready;
    const faces = [...document.fonts];
    const loaded = fam => faces.filter(f => f.family.replace(/"/g, '') === fam);
    const jost = loaded('BoothJost'), poppins = loaded('BoothPoppins');
    for (const el of document.querySelectorAll('image')) {
        const img = new Image();
        img.src = el.href.baseVal;
        await img.decode();
    }
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    return {jost: jost.length === 1 && jost[0].status === 'loaded',
            poppins: poppins.length === 3 && poppins.every(f => f.status === 'loaded')};
}"""


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _earth_href() -> str:
    return "data:image/jpeg;base64," + base64.b64encode(EARTH.read_bytes()).decode("ascii")


def render(out: Path) -> list[dict]:
    from playwright.sync_api import sync_playwright

    out.mkdir(parents=True, exist_ok=True)
    font = out / FONT
    if not font.is_file() or _sha(font) != _sha(FONT_SRC):
        # The frames' own copy: the booth kit carries data/booth/frames/ and nothing of the
        # kiosk's theme folder (git stores the one blob for both).
        shutil.copyfile(FONT_SRC, font)
    # A font file here that frames.json does not name is nobody's (Inter.ttf, until 27 Nov).
    for stale in out.iterdir():
        if stale.suffix.lower() in (".ttf", ".otf", ".woff", ".woff2") and stale.name != FONT:
            stale.unlink()
    faces = {"jost": font.as_uri(), "w": W, "h": H}
    faces.update(("p%d" % weight, (THEME / "fonts" / name).as_uri()) for weight, name in POPPINS.items())
    earth = _earth_href()
    src = PREVIEW / "src"
    src.mkdir(parents=True, exist_ok=True)
    made = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
            for frame in FRAMES:
                html = src / ("%s.html" % frame["id"])
                html.write_text(PAGE % dict(faces, svg=frame["svg"](earth)), encoding="utf-8")
                page.goto(html.as_uri())
                ready = page.evaluate(READY)
                if not (ready["jost"] and ready["poppins"]):
                    raise SystemExit("%s did not load in Chromium -- not rendering %s with a fallback face"
                                     % ("Jost" if not ready["jost"] else "Poppins", frame["id"]))
                png = page.screenshot(type="png", omit_background=True, clip={"x": 0, "y": 0, "width": W, "height": H})
                path = out / ("%s.png" % frame["id"])
                path.write_bytes(png)
                made.append({"id": frame["id"], "label_en": frame["label_en"], "label_th": frame["label_th"],
                             "file": path.name, "sha256": _sha(path), "window": list(frame["window"]),
                             "background": frame["background"], "date": frame["date"]})
        finally:
            browser.close()
    manifest = {"version": 1, "size": [W, H],
                "about": "Souvenir photo frames for the scan booth, in the check-in kiosk's look. Source: "
                         "scripts/render_booth_frames.py -- render again, never edit a PNG by hand (the sha256 pins).",
                "font": {"file": FONT, "sha256": _sha(font), "license": FONT_LICENSE},
                "frames": made}
    (out / "frames.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return made


def stand_in(width: int = 1920, height: int = 1080) -> bytes:
    """A camera-shaped grey frame with a plain head-and-shoulders silhouette: nobody's face."""
    from PIL import Image, ImageDraw, ImageFilter

    s = 2
    img = Image.new("RGB", (width * s, height * s))
    draw = ImageDraw.Draw(img)
    for row in range(height * s):                      # a soft studio wall, light at the top
        t = row / (height * s)
        g = int(176 - 52 * t)
        draw.line([(0, row), (width * s, row)], fill=(g, g + 3, g + 7))
    cx = width * s // 2
    shade = (78, 83, 90)
    draw.ellipse([cx - 430 * s, 690 * s, cx + 430 * s, 1500 * s], fill=shade)       # shoulders
    draw.rounded_rectangle([cx - 70 * s, 520 * s, cx + 70 * s, 760 * s], 40 * s, fill=shade)  # neck
    draw.ellipse([cx - 150 * s, 200 * s, cx + 150 * s, 590 * s], fill=shade)        # head
    img = img.filter(ImageFilter.GaussianBlur(1.2 * s)).resize((width, height), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()


def previews(out: Path, made: list[dict]) -> list[Path]:
    from datetime import datetime, timezone

    from PIL import Image

    from app import booth_photos

    booth_photos.FRAMES_DIR = out
    PREVIEW.mkdir(parents=True, exist_ok=True)
    shot = stand_in()
    (PREVIEW / "stand_in.jpg").write_bytes(shot)
    now = datetime.now(timezone.utc)
    paths, tiles = [], []
    for frame in made:
        framed = Image.open(io.BytesIO(booth_photos.compose(shot, frame["id"], when=now)))
        path = PREVIEW / ("%s_preview.png" % frame["id"])
        framed.save(path)
        paths.append(path)
        tiles.append(framed)
    gap = 40
    sheet = Image.new("RGB", (len(tiles) * W + (len(tiles) + 1) * gap, H + 2 * gap), (232, 234, 238))
    for i, tile in enumerate(tiles):
        sheet.paste(tile, (gap + i * (W + gap), gap))
    sheet_path = PREVIEW / "all_frames.png"
    sheet.resize((sheet.width // 2, sheet.height // 2), Image.Resampling.LANCZOS).save(sheet_path)
    paths.append(sheet_path)
    return paths


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-preview", action="store_true")
    args = ap.parse_args()
    made = render(OUT)
    for frame in made:
        print("%-6s %s  %s" % (frame["id"], frame["sha256"][:16], OUT / frame["file"]))
    if not args.no_preview:
        for path in previews(OUT, made):
            print("preview", path)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):  # pragma: no cover
        pass
    sys.exit(main())

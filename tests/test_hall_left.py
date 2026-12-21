"""HALL_SCREEN_LEFT_PCT (owner 28 Nov, the rehearsal's photo: the robot's box stands in front of the hall screen's left
side -- "อยากจะให้เหมือนเดิมแต่ให้สุดแค่ขอบกล่องตรงนั้น"): the ceremony show's stage, the hall's backdrop and its Thai line
start right of it; the stage's unit is 1% of the width left. 0 = the whole screen, as before."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest

from app import face_mirror
from app.config import settings

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
SHOW_CSS = (ROOT / "client" / "assets" / "ceremony-show.css").read_text(encoding="utf-8")


def _hello() -> dict:
    out, _voice = face_mirror._join(time.monotonic(), None)
    return json.loads(out[0])


def test_the_hello_says_how_much_of_the_left_to_keep_clear_only_when_set(monkeypatch):
    monkeypatch.setattr(settings, "hall_screen_left_pct", 0.0)
    hello = _hello()
    assert hello["type"] == "mirror_hello" and "left" not in hello          # (0: the whole screen, as before)
    monkeypatch.setattr(settings, "hall_screen_left_pct", 18.0)
    assert _hello()["left"] == 18.0


def test_the_page_takes_it_on_the_hall_not_on_the_chest_frame():
    line = re.search(r"if \(t === 'mirror_hello'\) document\.documentElement\.style\.setProperty\('--hall-left',\s*"
                     r"\(!mirrorFilm && [^;]*\+ 'vw'\);", PAGE)
    assert line, "the mirror socket's hello sets --hall-left, never in film mode"
    assert re.search(r"html\.mirror\.mirror-show \.mirror-sub \{[^}]*left: var\(--hall-left, 0vw\)", PAGE)
    assert re.search(r"html\.mirror\.mirror-show \.mirror-back \{[^}]*left: var\(--hall-left, 0vw\)", PAGE)


def test_the_stage_starts_beside_the_box_and_its_unit_is_the_width_left():
    stage = SHOW_CSS[SHOW_CSS.index("html.mirror.mirror-show .cs-stage {"):]
    stage = stage[:stage.index("}")]
    assert "--cu: min(calc((100vw - var(--hall-left, 0px)) / 100), 1.7778vh);" in stage
    assert "left: var(--hall-left, 0px);" in stage


# ---- the strip itself (28 Nov, the rehearsal's photos: a bright blue band beside the box during the dark opening) ----
# The stage, the backdrop and the line started right of the box, but the strip showed the page under them: the robot
# face's sky (html.app-shell body), its violet glow at the top left -- the brightest thing on the screen while the stage
# was black. The strip is black now, over every layer that runs the whole width; and a story is fitted right of it.

def _chromium(run):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright is not installed -- NOT checked here: the strip behind the box in a browser")
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--disable-webgl", "--disable-3d-apis"])
        except Exception as exc:
            pytest.skip("headless Chromium is not installed (%s) -- NOT checked here: the strip behind the box"
                        % str(exc).splitlines()[0])
        try:
            page = b.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
            return run(page)
        finally:
            b.close()


def _doc(cls: str, left: str | None, layers: str = "", story: bool = False) -> str:
    """The page's own stylesheet over an empty page in the show's state once the film's engine is in (its .cs-stage
    in the body: before it the whole page is black anyway), the hall's --hall-left as the hello sets it."""
    css = PAGE[PAGE.index("<style>") + 7:PAGE.index("</style>")]
    style = " style='--hall-left: %s'" % left if left else ""
    return ("<!doctype html><html class='%s'%s><head><style>%s</style></head><body%s>%s"
            "<div class='cs-stage' style='display:none'></div></body></html>"
            % (cls, style, css, " class='mirror-story'" if story else "", layers))


def _pixel(page, x: int, y: int) -> tuple:
    from io import BytesIO

    from PIL import Image
    png = page.screenshot(clip={"x": x, "y": y, "width": 1, "height": 1})
    return Image.open(BytesIO(png)).convert("RGB").getpixel((0, 0))


SHOW = "app-shell mirror mirror-show mirror-show-only"
# a story's frame (the page's own .mirror-stage, z 4, at the screen's left edge) and the walk's pictures
# (catwalk-music.js's layer: fixed, inset 0, z 6) -- both running the whole width, in colours no sky has
WIDE = ("<div class='mirror-stage'><div style='position:absolute;left:0;top:0;width:1920px;height:1080px;"
        "background:rgb(255,0,0)'></div></div>"
        "<div style='position:fixed;inset:0;z-index:6;background:rgba(0,255,0,.5)'></div>")


def test_the_strip_behind_the_box_is_black_over_the_faces_sky_a_story_and_the_walks_pictures():
    def run(page):
        got = {}
        for name, doc in (("sky", _doc(SHOW, "18vw")), ("wide", _doc(SHOW, "18vw", WIDE, story=True)),
                          ("unset", _doc(SHOW, None)), ("film", _doc(SHOW + " mirror-film", "18vw")),
                          ("face", _doc("app-shell mirror", "18vw"))):
            page.set_content(doc)
            # (the sky's violet glow is at the top left: 6% 4%)
            got[name] = [_pixel(page, 40, 40), _pixel(page, 330, 900), _pixel(page, 360, 40), _pixel(page, 1500, 600)]
        return got

    got = _chromium(run)
    black = (0, 0, 0)
    assert got["sky"][0] == black and got["sky"][1] == black, got["sky"]       # the whole strip, top to bottom
    assert got["sky"][2] != black, got["sky"]                                  # ... and nothing right of the box
    assert got["wide"][0] == black and got["wide"][1] == black, got["wide"]    # over a story and the walk's layer
    assert got["wide"][2] != black and got["wide"][3] != black, got["wide"]
    # unset (the sales room's 0), the robot's own chest frame (film) and a hall page outside the show: as before
    assert got["unset"][0] != black and got["film"][0] != black and got["face"][0] != black, got


def test_a_story_on_the_hall_is_fitted_right_of_the_box_in_the_show_mode_only():
    area = PAGE[PAGE.index("    function mirrorArea() {"):PAGE.index("    function mirrorFrameMode(")]

    def run(page):
        out = {}
        for name, cls in (("show", SHOW), ("face", "app-shell mirror")):
            page.set_content(_doc(cls, "18vw"))
            out[name] = page.evaluate("(src) => { var mirrorWide = false; eval(src); var a = mirrorArea();"
                                      " mirrorWide = true; return [a, mirrorArea()]; }", area)
        return out

    got = _chromium(run)
    (part, wide) = got["show"]
    assert abs(part[0] - (345.6 + 28.8)) < 0.01 and wide[:2] == [345.6, 0] and wide[2:] == [1920, 1080], got
    # outside the show mode (the face's copy on a screen without ?show=1) the box's strip is not this page's to keep
    (part, wide) = got["face"]
    assert abs(part[0] - 28.8) < 0.01 and wide == [0, 0, 1920, 1080], got

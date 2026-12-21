#!/usr/bin/env python3
"""
A page to look through the project computer's copy of the scan booth's guests (app/guest_archive.py): each guest's
name, the name Emma calls them, when they agreed and until when, and their scan pictures. Owner, 9 Dec 2026:
"ทำเป็นลิ้งให้ดูหน่อย จะได้ดูง่ายๆ" (the folder data\\faces\\archive, a folder a guest, was the only way to see them).

    start-archive-viewer.cmd                  double-click: opens http://127.0.0.1:8006/ in the browser
    python scripts/archive_viewer.py [--port 8006] [--no-browser]

What it holds to, as the notice the guests agreed to (data/policies/event-guest-v4.txt) says of these pictures --
"stays on our own machines ... not sent anywhere", for "our staff to check registrations":

* **This computer only.** It listens on 127.0.0.1 and answers only a Host of 127.0.0.1 / localhost (DNS rebinding):
  no other computer, phone or the internet can open it.
* **Read only, and live.** It reads the archive folder at each page load and changes nothing: a guest withdrawn or
  past their consent (deleted by the archive door) is gone from the page too. Nothing is copied or cached
  (Cache-Control: no-store); a guest past their consent's end and not yet purged is not shown.
* **No name in a URL or a log.** A picture's address is a random id for its folder (the browser keeps every URL in its
  history), and the request log is off.
"""
from __future__ import annotations

import argparse
import html
import re
import secrets
import sys
import threading
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import guest_archive  # noqa: E402

DEFAULT_PORT = 8006
BANGKOK = timezone(timedelta(hours=7))
MONTHS_TH = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
DAYS_TH = ["วันจันทร์", "วันอังคาร", "วันพุธ", "วันพฤหัสบดี", "วันศุกร์", "วันเสาร์", "วันอาทิตย์"]

_lock = threading.Lock()
_ids: dict[str, str] = {}      # folder path -> random id (stable while this runs)
_paths: dict[str, Path] = {}   # random id -> folder path


def _id_for(path: Path) -> str:
    key = str(path.resolve())
    with _lock:
        if key not in _ids:
            i = secrets.token_hex(8)
            _ids[key] = i
            _paths[i] = path
        return _ids[key]


def _when(text) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(BANGKOK)


def _day_th(t: datetime) -> str:
    return "%s %d %s %d" % (DAYS_TH[t.weekday()], t.day, MONTHS_TH[t.month - 1], t.year + 543)


def _date_th(t: datetime) -> str:
    return "%d %s %d" % (t.day, MONTHS_TH[t.month - 1], t.year + 543)


def guests() -> tuple[list[dict], int]:
    """The guests kept here, newest first, with their pictures; and how many are past their consent (not shown).
    A guest who withdrew is never shown either, even while a removal the booth asked for is still unfinished (a
    picture held open): `guest_archive._withdrawn`, the same check that refuses a late copy."""
    now = datetime.now(timezone.utc)
    rows, expired = [], 0
    for path, doc in guest_archive._records():
        c = doc.get("consent") or {}
        until = _when(c.get("expires_at"))
        if until is not None and until <= now:
            expired += 1
            continue
        given = _when(c.get("consent_at"))
        if given is None or guest_archive._withdrawn(str(doc.get("name") or ""), c.get("consent_at"), given, now):
            continue
        pics = [p for p in (doc.get("pictures") or [])
                if isinstance(p, str) and guest_archive._PICTURE_NAME.fullmatch(p) and (path / p).is_file()]
        rows.append({"id": _id_for(path), "name": str(doc.get("name") or ""), "said": str(doc.get("said") or ""),
                     "at": _when(c.get("consent_at")), "until": until, "version": str(c.get("consent_version") or ""),
                     "pictures": pics})
    rows.sort(key=lambda r: r["at"] or datetime.min.replace(tzinfo=BANGKOK), reverse=True)
    return rows, expired


def page() -> str:
    rows, expired = guests()
    e = html.escape
    out, day = [], object()     # (a sentinel: the first guest always opens a day, even one with no date)
    for r in rows:
        d = r["at"].date() if r["at"] else None
        if d != day:
            if out:
                out.append("</div></section>")
            day = d
            n = sum(1 for x in rows if (x["at"].date() if x["at"] else None) == d)
            out.append('<section class="day"><h2>%s <span>%d คน</span></h2><div class="grid">'
                       % (e(_day_th(r["at"])) if r["at"] else "ไม่ทราบวัน", n))
        pics = "".join('<button class="pic" type="button" data-src="/p/%s/%s"><img loading="lazy" src="/p/%s/%s" alt=""></button>'
                       % (r["id"], e(p), r["id"], e(p)) for p in r["pictures"]) or '<p class="none">ไม่มีรูป · no pictures</p>'
        said = r["said"] if r["said"] and r["said"] != r["name"] else ""
        meta = []
        if r["at"]:
            meta.append(r["at"].strftime("%H:%M") + " น.")
        if r["until"]:
            meta.append("เก็บถึง " + _date_th(r["until"]))
        v = re.search(r"(\d+)\s*$", r["version"])
        if v:
            meta.append("ยินยอมฉบับ " + v.group(1))
        out.append('<article class="guest" data-q="%s"><div class="who"><h3>%s</h3>%s<p class="meta">%s</p></div><div class="pics">%s</div></article>'
                   % (e((r["name"] + " " + said).lower()), e(r["name"]),
                      '<p class="said">Emma เรียกว่า “%s”</p>' % e(said) if said else "",
                      e(" · ".join(meta)), pics))
    if out:
        out.append("</div></section>")
    body = "".join(out) or '<p class="empty">ยังไม่มีแขกในสำเนานี้ · Nobody kept here yet</p>'
    total_pics = sum(len(r["pictures"]) for r in rows)
    note_expired = ('<p class="warn">หมดอายุแล้ว %d คน (ไม่แสดง) — จะถูกลบเมื่อเปิด start-guest-archive.cmd</p>' % expired) if expired else ""
    return PAGE.replace("{{COUNT}}", "%d คน · รูป %d รูป" % (len(rows), total_pics)) \
               .replace("{{EXPIRED}}", note_expired).replace("{{BODY}}", body) \
               .replace("{{FOLDER}}", e(str(guest_archive.folder())))


PAGE = """<!doctype html>
<html lang="th"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><meta name="referrer" content="no-referrer">
<title>Emma · รูปสแกนหน้าแขก (เครื่องนี้เท่านั้น)</title>
<style>
:root { --bg: #F3F2F1; --card: #fff; --ink: #252423; --ink2: #605E5C; --ink3: #8A8886; --line: #E1DFDD; --head: #0B1530; --acc: #0F6CBD; }
* { box-sizing: border-box; } body { margin: 0; background: var(--bg); color: var(--ink); font: 15px/1.5 "Segoe UI", "Leelawadee UI", Tahoma, sans-serif; }
header { position: sticky; top: 0; z-index: 2; display: flex; flex-wrap: wrap; align-items: center; gap: 10px 18px; padding: 14px 22px; background: var(--head); color: #fff; }
header h1 { margin: 0; font-size: 18px; font-weight: 600; } header h1 small { display: block; font-size: 12px; font-weight: 400; color: #A9C7EE; letter-spacing: .04em; }
.count { color: #C9D6EA; font-size: 14px; } header input { margin-left: auto; width: min(320px, 100%); height: 38px; padding: 0 12px; border: 0; border-radius: 6px; font: inherit; }
.notice { margin: 14px 22px 0; padding: 10px 14px; border-radius: 8px; background: #FFF4CE; color: #5C4400; font-size: 13px; overflow-wrap: anywhere; }
.warn { margin: 8px 22px 0; color: #C50F1F; font-size: 13px; }
main { padding: 6px 22px 60px; } .day h2 { margin: 22px 0 10px; font-size: 16px; } .day h2 span { font-weight: 400; color: var(--ink2); font-size: 13px; margin-left: 6px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(420px, 100%), 1fr)); gap: 12px; }
.guest { display: flex; flex-direction: column; gap: 10px; padding: 14px; background: var(--card); border: 1px solid var(--line); border-radius: 10px; }
.who h3 { margin: 0; font-size: 17px; } .said { margin: 0; color: var(--ink2); font-size: 14px; } .meta { margin: 2px 0 0; color: var(--ink3); font-size: 12px; }
.pics { display: flex; flex-wrap: wrap; gap: 8px; } .pic { padding: 0; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; background: #eee; cursor: zoom-in; }
.pic img { display: block; width: 86px; height: 86px; object-fit: cover; } .pic:focus-visible { outline: 3px solid var(--acc); outline-offset: 2px; }
.none, .empty { color: var(--ink3); } .empty { text-align: center; padding: 60px 0; }
.big { position: fixed; inset: 0; z-index: 9; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px;
  padding: 16px; background: rgba(11,21,48,.9); cursor: zoom-out; }
.big .bar { display: flex; align-items: center; gap: 12px; max-width: 100%; color: #fff; font-size: 17px; cursor: default; }
.big .bar b { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .big .bar span { color: #C9D6EA; font-size: 14px; white-space: nowrap; }
.big .x { flex: none; height: 36px; padding: 0 14px; border: 1px solid rgba(255,255,255,.45); border-radius: 6px; background: transparent; color: #fff; font: inherit; font-size: 14px; cursor: pointer; }
.big .stage { display: flex; align-items: center; gap: 12px; max-width: 100%; }
.big img { max-width: min(80vw, 900px); max-height: calc(100vh - 110px); border-radius: 10px; box-shadow: 0 20px 60px rgba(0,0,0,.5); cursor: default; }
.big .nav { flex: none; width: 48px; height: 48px; border: 0; border-radius: 50%; background: rgba(255,255,255,.16); color: #fff; font-size: 30px; line-height: 1; cursor: pointer; }
.big .nav:hover, .big .x:hover { background: rgba(255,255,255,.28); } .big .nav.off { visibility: hidden; }
.big button:focus-visible { outline: 3px solid #fff; outline-offset: 2px; }
@media (max-width: 600px) { .big img { max-width: calc(100vw - 32px); } .big .nav { position: fixed; bottom: 18px; } .big .prev { left: 18px; } .big .next { right: 18px; } }
.hide { display: none !important; }
</style></head><body>
<header><h1>Emma · รูปสแกนหน้าของแขก<small>GUEST FACE SCANS · THIS COMPUTER ONLY</small></h1><span class="count">{{COUNT}}</span>
<input id="q" type="search" placeholder="ค้นชื่อ · Search a name" autocomplete="off" aria-label="ค้นชื่อ"></header>
<p class="notice">เปิดได้เฉพาะในคอมเครื่องนี้ — ข้อมูลไม่ออกนอกเครื่อง · ตามข้อความที่แขกยินยอม: ใช้ให้ Emma จำและทักทาย สำรองข้อมูล และให้เจ้าหน้าที่ตรวจการลงทะเบียนเท่านั้น
ห้ามถ่ายหน้าจอ คัดลอก หรือส่งต่อรูปเหล่านี้ · แขกที่ถอนความยินยอมหรือหมดอายุจะหายไปเอง · โฟลเดอร์: {{FOLDER}}</p>
{{EXPIRED}}
<main id="list">{{BODY}}</main>
<script>
(function () {
  var q = document.getElementById("q");
  q.addEventListener("input", function () {
    var v = q.value.trim().toLowerCase();
    document.querySelectorAll(".guest").forEach(function (g) { g.classList.toggle("hide", !!v && g.getAttribute("data-q").indexOf(v) < 0); });
    document.querySelectorAll(".day").forEach(function (d) { d.classList.toggle("hide", !d.querySelector(".guest:not(.hide)")); });
  });
  // The big picture: the guest's name, "2 / 4", flip with the arrows (or the keyboard), close with the button, Esc or a
  // click outside the picture. Focus goes back to the small picture it came from.
  var view = null;
  function shut() { if (!view) return; var from = view.from; view.el.remove(); view = null; if (from) from.focus(); }
  function show(i) {
    var n = view.srcs.length; view.i = (i + n) % n;
    view.img.src = view.srcs[view.i]; view.num.textContent = (view.i + 1) + " / " + n;
  }
  function open(b) {
    var card = b.closest(".guest"), pics = Array.prototype.slice.call(card.querySelectorAll(".pic"));
    var o = document.createElement("div"); o.className = "big"; o.setAttribute("role", "dialog"); o.setAttribute("aria-modal", "true");
    o.innerHTML = '<div class="bar"><b></b><span></span><button class="x" type="button">ปิด ✕</button></div>' +
      '<div class="stage"><button class="nav prev" type="button" aria-label="รูปก่อนหน้า">‹</button><img alt="">' +
      '<button class="nav next" type="button" aria-label="รูปถัดไป">›</button></div>';
    o.querySelector("b").textContent = card.querySelector("h3").textContent;
    o.setAttribute("aria-label", card.querySelector("h3").textContent);
    if (pics.length < 2) o.querySelectorAll(".nav").forEach(function (x) { x.classList.add("off"); });
    document.body.appendChild(o);
    view = { el: o, from: b, img: o.querySelector("img"), num: o.querySelector(".bar span"),
             srcs: pics.map(function (p) { return p.getAttribute("data-src"); }), i: 0 };
    show(pics.indexOf(b)); o.querySelector(".x").focus();
  }
  document.addEventListener("click", function (ev) {
    if (view) {
      if (ev.target.closest(".prev")) return show(view.i - 1);
      if (ev.target.closest(".next")) return show(view.i + 1);
      if (ev.target.closest(".x") || !ev.target.closest(".bar, img")) shut();
      return;
    }
    var b = ev.target.closest(".pic"); if (b) open(b);
  });
  document.addEventListener("keydown", function (ev) {
    if (!view) return;
    if (ev.key === "Escape") { ev.preventDefault(); shut(); }
    else if (ev.key === "ArrowLeft") show(view.i - 1);
    else if (ev.key === "ArrowRight") show(view.i + 1);
    else if (ev.key === "Tab") {   // keep the keyboard inside the big picture
      var f = Array.prototype.filter.call(view.el.querySelectorAll("button"), function (x) { return !x.classList.contains("off"); });
      var k = f.indexOf(document.activeElement);
      ev.preventDefault(); f[(k + (ev.shiftKey ? f.length - 1 : 1)) % f.length].focus();
    }
  });
})();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "archive-viewer"
    sys_version = ""

    def log_message(self, *args):   # no request log: a picture's id is nobody's name, but keep nothing anyway
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        port = self.server.server_address[1]
        if (self.headers.get("Host") or "").lower() not in ("127.0.0.1:%d" % port, "localhost:%d" % port):
            return self._send(403, b"this computer only", "text/plain; charset=utf-8")
        path = self.path.split("?", 1)[0]
        if path == "/":
            return self._send(200, page().encode("utf-8"), "text/html; charset=utf-8")
        if path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        parts = path.split("/")
        if len(parts) == 4 and parts[1] == "p" and guest_archive._PICTURE_NAME.fullmatch(parts[3]):
            with _lock:
                folder = _paths.get(parts[2])
            if folder is not None:
                base = guest_archive.folder().resolve()
                f = (folder / parts[3]).resolve()
                if f.parent == folder.resolve() and f.parent.parent == base and f.is_file():
                    try:
                        return self._send(200, f.read_bytes(), "image/jpeg")
                    except OSError:
                        pass
        return self._send(404, b"not found", "text/plain; charset=utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Look through the guest archive, on this computer only.")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):     # Thai lines, even when the output is not a console (cp1252 there)
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    url = "http://127.0.0.1:%d/" % args.port
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        print("เปิดอยู่แล้ว (หรือพอร์ต %d ไม่ว่าง) — เปิด %s ในเบราว์เซอร์" % (args.port, url))
        if not args.no_browser:
            webbrowser.open(url)
        return 1
    print("ดูรูปสแกนหน้าของแขก: %s  (เฉพาะเครื่องนี้ · ปิดหน้าต่างนี้เพื่อหยุด)" % url)
    print("%d คนในสำเนา · โฟลเดอร์ %s" % (guest_archive.count(), guest_archive.folder()))
    if not args.no_browser:
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

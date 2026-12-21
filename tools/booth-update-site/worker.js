// The scan booth's update site (owner 8 Dec 2026: "อัพเดทผ่านไวไฟ จะได้ไม่ต้องลงไปที่ตู้หลายรอบ").
//
// scripts/booth_run.py on the booth PC asks /latest.json every 10 minutes and downloads /emma-scan-booth-update.zip
// when it is newer; scripts/pack_scan_booth.py --update --publish puts a new version here (scripts/booth_update_site.py
// writes this Worker's config and deploys it with its two files).
//
// Every answer but /health wants the booth's download token (scripts/booth_update.py download_token: an HMAC of
// GUEST_SYNC_KEY for this purpose only) -- from the booth in the Authorization header, or ?t= in the one link staff
// open on the booth PC for its first install. This Worker keeps the token's sha256 (TOKEN_SHA256), never the token or
// the key. It is trusted for nothing: the booth checks the signature (GUEST_SYNC_KEY) and every file's hash itself.
//
// /seen: what each booth said on its last ask (the version it runs, what it is doing), so the team can see an update
// land without walking down to the booth. Kept in KV (SEEN), one key per station.
const FILES = new Set(["/latest.json", "/emma-scan-booth-update.zip"]);

function text(body, status = 200) {
  return new Response(body, { status, headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" } });
}

async function sha256hex(s) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function same(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

// What a booth says about itself: printable ASCII, short. Never a name, never anything from a guest.
const clean = (v, n) => String(v || "").replace(/[^\x20-\x7e]/g, "").slice(0, n);

export default {
  async fetch(req, env, ctx) {
    const url = new URL(req.url);
    if (url.pathname === "/health") return text("ok");
    if (req.method !== "GET" && req.method !== "HEAD") return text("method not allowed", 405);
    const auth = req.headers.get("Authorization") || "";
    const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : url.searchParams.get("t") || "";
    if (!token || !env.TOKEN_SHA256 || !same(await sha256hex(token), env.TOKEN_SHA256)) return text("not allowed", 401);

    if (url.pathname === "/seen") {
      const out = {};
      if (env.SEEN) {
        const list = await env.SEEN.list({ prefix: "station:" });
        for (const k of list.keys) out[k.name.slice(8)] = JSON.parse((await env.SEEN.get(k.name)) || "null");
      }
      return new Response(JSON.stringify(out), { headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
    }
    if (!FILES.has(url.pathname)) return text("not found", 404);

    const station = clean(req.headers.get("X-Booth-Station"), 40);
    if (url.pathname === "/latest.json" && station && env.SEEN) {
      ctx.waitUntil(env.SEEN.put("station:" + station, JSON.stringify({
        have: clean(req.headers.get("X-Booth-Have"), 80),
        state: clean(req.headers.get("X-Booth-State"), 200),
        at: new Date().toISOString(),
      })));
    }
    // The file itself, asked without the token; never kept by a cache on the way.
    const res = await env.ASSETS.fetch(new Request(new URL(url.pathname, url.origin), { method: req.method }));
    const out = new Response(res.body, res);
    out.headers.set("Cache-Control", "no-store");
    if (url.pathname.endsWith(".zip")) out.headers.set("Content-Disposition", 'attachment; filename="emma-scan-booth-update.zip"');
    return out;
  },
};

/* A run of places or items (TEMPLATES.drill, TEMPLATES.stack): each is a picture over the whole screen, cut to as she
   names it, its name large above the subtitle and lit word by word, its sub line under it; a figure it carries stands
   big beside the name. Items named close together are queued and each stays up DWELL_MS at least. Drawings (plans, the
   developer's timelines) are shown whole on their own sheet; the unit comparison ends with its plans side by side. */
(function () {
  'use strict';
  var SW = window.StoryWide;
  var MOVES = ['push', 'right', 'pull', 'left'];

  function build(S, p) {
    var items = (p.items || []).filter(function (it) { return it && it.asset; });
    var n = Math.max(1, S.n || (S.data.beats || []).length);
    var u = S.LH * 0.009;                              // one unit of the stage, in px
    var capBottom = Math.round(S.LH - S.TF + 1.2 * u);
    var total = 0, i;
    for (i = 0; i < n; i++) total += SW.secs(S, i);
    var timeline = S.data.id === 'developer_projects';   // timelines on white, shown whole
    var white = function () { return timeline; };
    var drawing = function (it) { return it.asset_kind === 'plan' || white(it); };
    var twoUp = items.length === 2 && items.every(function (it) { return it.asset_kind === 'plan'; });
    var lastLine = items.reduce(function (m, it) { return Math.max(m, typeof it.line === 'number' ? it.line : -1); }, -1);

    var steps = items.length > 1 ? SW.steps(S, items.length) : null;
    var capH = Math.round(17 * u);                     // room for a name, its sub line and a figure
    var shots = items.map(function (it, k) {
      var d = drawing(it);
      var sh = SW.shot(S, it.asset, d ? { move: '', fit: 'contain', lift: 0 } : { move: MOVES[k % 4], secs: total / items.length + 2 });
      if (d) {
        var cam = sh.querySelector('.sw-cam'), st = cam.style;
        cam.classList.add('sq-sheet');
        if (white(it)) cam.classList.add('sq-white');
        st.inset = 'auto';
        st.top = Math.round(white(it) ? 2 * u : 8 * u) + 'px';
        st.bottom = (capBottom + (white(it) ? Math.round(14.5 * u) : capH)) + 'px';
        st.left = st.right = white(it) ? '3.4%' : '6%';
      }
      return sh;
    });
    var caps = items.map(function (it) {
      var c = S.add(SW.el('div', 'sq-cap'));
      c.style.bottom = capBottom + 'px';
      var tx = c.appendChild(SW.el('div', 'sq-tx'));
      var name = tx.appendChild(SW.words(it.label_en || '', 'sq-name'));
      if (it.sub_en) tx.appendChild(SW.el('div', 'sq-sub', SW.tidy(it.sub_en)));
      var v = it.value ? S.valueNode(it.value, 'sq-v') : null;
      if (v) c.appendChild(SW.el('div', 'sq-val')).appendChild(v.node);
      c._name = name; c._v = v;
      return c;
    });

    var cur = -1, queue = [], shownAt = -1e9, waiting = false, fired = -1, closed = false, two = null, intro = false;
    var DWELL_MS = 1200;                               // longer than the cut itself: a place that only flashes past is never seen

    function capOut(k) {
      var c = caps[k];
      if (!c || !c.classList.contains('on')) return;
      c.classList.remove('on'); c.classList.add('out');
      S.later(500, function () { c.classList.remove('out'); });
    }
    function show(k) {
      if (k === cur || !shots[k]) return;
      var from = cur >= 0 ? shots[cur] : intro && k !== 0 ? shots[0] : null;
      if (cur >= 0) capOut(cur);
      cur = k;
      SW.cut(S, shots[k], from);
      if (steps) steps.at(k);
      var c = caps[k];
      c.classList.remove('out');
      if (S.instant) { c.classList.add('on'); SW.light(S, c._name, 0); if (c._v) c._v.go(); return; }
      S.later(from ? 420 : 250, function () {
        if (cur !== k) return;
        c.classList.add('on');
        SW.light(S, c._name, Math.min(1.2, SW.secs(S, items[k].line || 0) * 0.5));
        if (c._v) S.later(500, c._v.go);
      });
    }
    function pump() {
      if (waiting || !queue.length || S.dead || closed) return;
      var wait = shownAt + DWELL_MS - Date.now();
      if (wait > 0 && !S.instant) { waiting = true; S.later(wait, function () { waiting = false; pump(); }); return; }
      shownAt = Date.now();
      show(queue.shift());
      pump();
    }

    // the two plans side by side, the same size, each with its name and its figure
    function sideBySide() {
      if (two || !twoUp) return;
      closed = true; queue = [];
      two = S.add(SW.el('div', 'sq-two'));
      two.style.bottom = capBottom + 'px';
      two.style.top = Math.round(8 * u) + 'px';
      items.forEach(function (it) {
        var col = two.appendChild(SW.el('div', 'sq-col'));
        var pic = col.appendChild(SW.el('div', 'sq-pic'));
        pic.appendChild(S.img(it.asset));
        var lab = col.appendChild(SW.el('div', 'sq-lab'));
        lab.appendChild(SW.el('div', 'sq-name2', it.label_en || ''));
        if (it.value) { var v = S.valueNode(it.value, 'sq-v'); lab.appendChild(SW.el('div', 'sq-val')).appendChild(v.node); v.go(); }
      });
      if (cur >= 0) capOut(cur);                       // the single plan and its caption step aside
      if (S.instant) { two.classList.add('on'); shots.forEach(function (s) { s.classList.remove('on'); }); return; }
      S.later(160, function () { two.classList.add('on'); });
      S.later(900, function () { shots.forEach(function (s) { s.classList.remove('on'); }); });
    }

    return {
      beat: function (i) {
        if (closed) return;
        // her opening line names none of them: the first picture is up already (its name waits for its own line)
        if (i === 0 && cur < 0 && shots[0] && !items.some(function (it) { return it.line === 0; })) { intro = true; SW.cut(S, shots[0], null); }
        items.forEach(function (it, k) { if (it.line === i && k !== cur && queue.indexOf(k) < 0) { queue.push(k); fired = k; } });
        if (twoUp && lastLine >= 0 && i > lastLine) S.later(S.instant ? 0 : 900, sideBySide);
        pump();
      },
      rest: function () {
        if (S.dead || !items.length) return;
        if (twoUp) { sideBySide(); return; }
        queue = [];
        var last = fired >= 0 ? fired : (cur >= 0 ? cur : items.length - 1);
        if (cur !== last) show(last);
        shots[last].classList.add('on', 'sw-cutdone');
        var c = caps[last];
        c.classList.remove('out');
        c.classList.add('on');
        c._name.classList.add('on', 'sw-all');          // lit at once
        if (c._v) c._v.go();
        if (steps) steps.at(last);
      }
    };
  }

  // ======================================================================== the developer's skyline
  // developer_projects (marketing's review, 25 Nov: "Sales kit.svg เอาไฟล์นี้มาทำโมชั่นให้สวย ... ค่อยไล่ทีละโครงการเป็นโมชั่น
  // แบบเฟด ไปจนครบทุกโครงการ"): the Sales Kit's skyline, its buildings cut out one by one (p.skyline.projects, each
  // placed in the kit's own units) on an empty night horizon. The camera comes down close to the run of projects one
  // line names and pans along with her -- one zoom for all of them, so a name stays where it was put -- and each
  // building fades up the moment she says its name: found in her transcript on the engine's own clock (S.clock), not
  // on the line's cue word alone (five names share a line); with no transcript to go on, the line's beat and where in
  // the line the name sits (`at`). Its name and years come up on a leader line, clear of every roof under it. After
  // the last one a column of light rises where Embassy World is next, and the camera pulls back to the whole skyline
  // with every name on it. Nothing below S.TF but the dark ground.
  function isNum(x) { return typeof x === 'number' && isFinite(x); }
  var PUNCT = /[\s\u200b\u200c\u200d\-\u2010-\u2015.,!?'"\u201c\u201d\u2018\u2019()\u2026:;\u00b7\/\u3001\u3002\uff0c\uff01\uff1f]+/g;
  function norm(s) { return String(s == null ? '' : s).toLowerCase().replace(PUNCT, ''); }   // (the clock's own)

  function skyline(S, p) {
    var sk = p.skyline || {}, el = SW.el;
    var items = (sk.projects || []).filter(function (it) {
      return it && it.asset && isNum(it.x) && isNum(it.x1) && isNum(it.x2) && isNum(it.y1) && typeof it.line === 'number';
    });
    if (items.length < 2) throw new Error('skyline: no projects');
    var nx = sk.next && isNum(sk.next.x) && isNum(sk.next.x1) && isNum(sk.next.x2) && isNum(sk.next.y1) && typeof sk.next.line === 'number' ? sk.next : null;
    var marks = items.concat(nx ? [nx] : []);          // what carries a name: the projects as she says them, then the next
    var LW = S.LW, LH = S.LH, TF = S.TF, u = LH * 0.009;
    function lo(f) { return Math.min.apply(null, marks.map(f)); }
    function hi(f) { return Math.max.apply(null, marks.map(f)); }
    var BASE = isNum(sk.y2) ? sk.y2 : hi(function (m) { return isNum(m.y2) ? m.y2 : m.y1; });
    var X1 = isNum(sk.x1) ? sk.x1 : lo(function (m) { return m.x1; }) - 10;
    var X2 = isNum(sk.x2) ? sk.x2 : hi(function (m) { return m.x2; }) + 10;
    var cueAt = Array.isArray(sk.at) ? sk.at : [];
    // on screen, px: a name and its years close up; the names alone on the whole skyline (3.2 units = read from 6 m)
    var NEAR = 4.3 * u, FAR = 3.3 * u, LEADER = 2.6 * u, GAP = 1.3 * u, PAD = 4.2 * u;
    var VIEW_B = TF - 1.8 * u;

    var sky = S.add(el('div', 'dp-sky'));
    var cam = S.add(el('div', 'dp-cam'));
    var head = S.add(el('div', 'dp-head'));
    var title = head.appendChild(SW.words(sk.title_en || '', 'dp-title'));
    var sub = sk.sub_en ? head.appendChild(el('div', 'dp-sub', SW.tidy(sk.sub_en))) : null;
    void sky;

    // ---- the labels, measured once at a reference size (a label scales with its font)
    var REF = 100;
    function label(m, cls, years) {
      var n = cam.appendChild(el('div', 'dp-lab ' + cls + (m === nx ? ' dp-next' : '')));
      n.style.fontSize = REF + 'px';
      n._name = n.appendChild(SW.words(m.label_en || '', 'dp-name'));
      if (years && m.sub_en) n.appendChild(el('div', 'dp-yr', SW.tidy(m.sub_en)));
      measure(n);
      return n;
    }
    function measure(n) {
      var keep = n.style.fontSize;
      n.style.fontSize = REF + 'px';
      n._w = n.offsetWidth || REF * 6;
      n._h = n.offsetHeight || REF * 1.3;
      n.style.fontSize = keep;
    }
    var near = marks.map(function (m) { return label(m, 'dp-near', true); });
    var far = marks.map(function (m) { return label(m, 'dp-far', m === nx); });     // (what is next keeps its word)

    // ---- every name's place at zoom k (screen px per kit unit): above or below its building, on its own leader,
    // clear of every roof under it and of the names already put on that side
    function roofUnder(x0, x1) {
      var top = Infinity;
      marks.forEach(function (b) { if (b.x2 > x0 && b.x1 < x1) top = Math.min(top, b.y1); });
      return top;
    }
    // Distances are counted outward from the horizon (s: the label's edge nearest the skyline). Two names that
    // would touch: the one whose leader would run through the other goes nearer; a name a leader runs through is
    // moved out past that leader's own name (a line through a word reads as a strike-through).
    function place(nodes, k, size) {
      var pad = PAD / k, gap = GAP / k, L = [];
      marks.forEach(function (m, j) {
        var n = nodes[j], w = n._w * size / REF / k, h = n._h * size / REF / k, below = m.side === 'below';
        var roof = isNum(m.y) ? m.y : m.y1, x0 = m.x - w / 2, x1 = m.x + w / 2;
        var base = below ? 0 : BASE - roof;
        var s = below ? LEADER / k : BASE - Math.min(roof - LEADER / k, roofUnder(x0 - pad, x1 + pad) - gap);
        L.push({ j: j, x: m.x, x0: x0, x1: x1, h: h, below: below, base: base, s: s, roof: roof });
      });
      function inside(x, o) { return x > o.x0 - pad && x < o.x1 + pad; }
      for (var it = 0; it < 80; it++) {
        var changed = false;
        for (var a = 0; a < L.length; a++) {
          for (var b = 0; b < L.length; b++) {
            var A = L[a], B = L[b];
            if (a === b || A.below !== B.below || !(A.x1 + pad > B.x0 && A.x0 - pad < B.x1)) continue;
            if (inside(B.x, A) && !inside(A.x, B) && A.s + A.h > B.base && A.s < B.s) {   // B's leader runs through A
              A.s = B.s + B.h + gap; changed = true; continue;
            }
            if (a < b && A.s < B.s + B.h + gap && B.s < A.s + A.h + gap) {   // the two names touch
              var aIn = inside(A.x, B), bIn = inside(B.x, A), outA;
              if (aIn !== bIn) outA = bIn;                                    // (who would be crossed goes out)
              else outA = A.s !== B.s ? A.s > B.s : A.x > B.x;
              if (outA) A.s = B.s + B.h + gap; else B.s = A.s + A.h + gap;
              changed = true;
            }
          }
        }
        if (!changed) break;
      }
      var out = [];
      L.forEach(function (o) {
        var r = o.below ? { t: BASE + o.s, b: BASE + o.s + o.h, from: BASE, to: BASE + o.s }
                        : { t: BASE - o.s - o.h, b: BASE - o.s, from: o.roof, to: BASE - o.s };
        r.x0 = o.x0; r.x1 = o.x1; r.j = o.j;
        out[o.j] = r;
      });
      return out;
    }
    function extent(rs, idx) {
      var e = { x0: Infinity, x1: -Infinity, t: Infinity, b: BASE };
      idx.forEach(function (j) {
        var m = marks[j], r = rs[j];
        e.x0 = Math.min(e.x0, m.x1, r.x0); e.x1 = Math.max(e.x1, m.x2, r.x1);
        e.t = Math.min(e.t, m.y1, r.t); e.b = Math.max(e.b, r.b);
      });
      return e;
    }
    // the zoom at which every run fits the screen (width) above the subtitle (height), and each run's framing
    function fit(nodes, size, runs, kMax, top, kMin, under) {
      var k = kMax, rs;
      for (var tries = 0; tries < 8; tries++) {
        rs = place(nodes, k, size);
        var k2 = kMax;
        runs.forEach(function (idx) {
          var e = extent(rs, idx), need = (e.b - e.t) * k, room = VIEW_B - top;
          k2 = Math.min(k2, LW * 0.92 / (e.x1 - e.x0), need > room ? k * room / need * 0.99 : k2);
        });
        k2 = Math.max(k2, kMin);                       // (names taller than the room do not shrink the buildings away)
        var done = Math.abs(k2 - k) < 0.004 * k;
        k = k2;
        if (done) break;
      }
      rs = place(nodes, k, size);
      return { k: k, rs: rs, views: runs.map(function (idx) {
        var e = extent(rs, idx), free = Math.max(0, VIEW_B - top - (e.b - e.t) * k);
        return { k: k, idx: idx, cx: (e.x0 + e.x1) / 2, yb: VIEW_B - free * under - (e.b - BASE) * k };
      }) };
    }
    var lines = [];
    marks.forEach(function (m) { if (lines.indexOf(m.line) < 0) lines.push(m.line); });
    lines.sort(function (a, b) { return a - b; });
    var runs = lines.map(function (ln) {
      var idx = [];
      marks.forEach(function (m, j) { if (m.line === ln) idx.push(j); });
      return idx;
    });
    var all = marks.map(function (m, j) { return j; });
    var kWhole = LW * 0.95 / (X2 - X1), whole, close, wholeRs;
    function frame() {
      whole = fit(far, FAR, [all], kWhole, 0.2 * LH, kWhole * 0.6, 0.3).views[0];
      close = fit(near, NEAR, runs, LW * 0.92 / 240, 0.035 * LH, whole.k * 1.4, 0.25);
      whole.cx = (X1 + X2) / 2;
      wholeRs = place(far, whole.k, FAR);
    }
    frame();
    var S1 = Math.max(close.k, whole.k);               // the world is laid out at its closest zoom: never scaled up
    function wx(x) { return (x - X1) * S1; }
    function wy(y) { return y * S1; }
    function box(n, x0, y0, x1, y1) {
      n.style.left = wx(x0).toFixed(1) + 'px';
      n.style.top = wy(y0).toFixed(1) + 'px';
      n.style.width = ((x1 - x0) * S1).toFixed(1) + 'px';
      n.style.height = ((y1 - y0) * S1).toFixed(1) + 'px';
      return n;
    }

    // ---- the world: the horizon, a mark where each one will stand, the buildings, the column of what is next
    var horizon = box(cam.appendChild(el('i', 'dp-horizon')), X1, BASE - 0.35, X2, BASE + 0.35);
    var dots = marks.map(function (m) {
      return box(cam.appendChild(el('i', 'dp-dot' + (m === nx ? ' dp-ring' : ''))), m.x - 1.5, BASE - 1.5, m.x + 1.5, BASE + 1.5);
    });
    var stack = Array.isArray(sk.order_bottom_up) ? sk.order_bottom_up : [];   // the kit's own back-to-front order
    var blds = marks.map(function (m, j) {
      if (m === nx) return null;
      var b = box(cam.appendChild(el('div', 'dp-b')), m.x1, m.y1, m.x2, isNum(m.y2) ? m.y2 : BASE);
      b.style.zIndex = String(2 + Math.max(0, stack.indexOf(j)));
      b.appendChild(S.img(m.asset, 'dp-img'));
      return b;
    });
    box(cam.appendChild(el('i', 'dp-fog')), X1, BASE - 8, X2, BASE + 1.2);
    var beam = nx ? box(cam.appendChild(el('div', 'dp-beam')), nx.x1, nx.y1, nx.x2, BASE) : null;
    if (beam) beam.appendChild(el('i', 'dp-beam-in'));

    // a label in the world for its view: its font, its box and its leader, all at that view's zoom
    function setLabel(n, r, k, size) {
      var m = marks[r.j], f = size * S1 / k;
      n.style.fontSize = f.toFixed(2) + 'px';
      n.style.left = wx(r.m ? r.m.x : marks[r.j].x).toFixed(1) + 'px';         // (its middle: translateX(-50%))
      n.style.top = wy(r.t).toFixed(1) + 'px';
      var ln = n._lead || (n._lead = cam.appendChild(el('i', 'dp-lead' + (m.side === 'below' ? ' dp-dn' : ' dp-up') + (m === nx ? ' dp-next' : ''))));
      var a = Math.min(r.from, r.to), b = Math.max(r.from, r.to), thick = Math.max(1.5, 0.17 * u) * S1 / k, inset = 0.5 * u / k;
      ln.style.left = (wx(m.x) - thick / 2).toFixed(1) + 'px';
      ln.style.width = thick.toFixed(2) + 'px';
      ln.style.top = wy(a + inset).toFixed(1) + 'px';
      ln.style.height = Math.max(0, wy(b - inset) - wy(a + inset)).toFixed(1) + 'px';
    }
    function labels() {
      close.rs.forEach(function (r) { setLabel(near[r.j], r, close.k, NEAR); });
      wholeRs.forEach(function (r) { setLabel(far[r.j], r, whole.k, FAR); });
    }
    labels();

    // ---- the camera: transform only, one move at a time
    function aim(v, ms) {
      var tx = LW / 2 - v.k * (v.cx - X1), ty = v.yb - v.k * BASE;
      cam.style.setProperty('--dp-ms', (ms || 1500) + 'ms');
      cam.style.transform = 'translate3d(' + tx.toFixed(1) + 'px,' + ty.toFixed(1) + 'px,0) scale(' + (v.k / S1).toFixed(5) + ')';
    }
    var at = null;                                      // the view the camera is on (null: the whole skyline)
    function aimAt(q, ms) { at = q; aim(q == null ? whole : close.views[q], ms); }
    aimAt(null);
    head.style.bottom = Math.round(LH - whole.yb + 10 * u) + 'px';     // the opening: over the empty horizon
    // The names were measured in whatever font was there: the film's own (Kantalad, font-display block) may still be
    // on its way, and its words are wider -- two names a font apart read as one ("View Art on the Hill"). Once it is
    // in: measured again, framed again (the world's scale and the buildings stay), the camera on the same view.
    try {
      if (document.fonts && document.fonts.status !== 'loaded') {
        document.fonts.ready.then(function () {
          if (S.dead) return;
          near.concat(far).forEach(measure);
          frame();
          labels();
          if (!pulled) head.style.bottom = Math.round(LH - whole.yb + 10 * u) + 'px';
          aim(at == null ? whole : close.views[at], 700);
        });
      }
    } catch (e) { /* (no font API: the first measure stands) */ }
    function show(n) {
      if (!n || n.classList.contains('on')) return;
      n.classList.add('on');
      SW.light(S, n._name, 0.6);
      if (n._lead) n._lead.classList.add('on');
    }
    function hide(n) { if (n) { n.classList.remove('on'); n.classList.add('gone'); if (n._lead) n._lead.classList.remove('on'); } }

    // ---- when she says each name
    var said = marks.map(function () { return null; }), found = marks.map(function () { return -1; });
    var shown = marks.map(function () { return false; }), firedAt = [], runOf = [], camGo = runs.map(function () { return 0; });
    runs.forEach(function (idx, q) { idx.forEach(function (j) { runOf[j] = q; }); });
    var lastShown = 0, pulled = false, closed = false, started = false, nextAt = 0;
    var LEAD = 1.05, AFTER = 0.8, STEP = 0.36, SETTLE = 900, HEARD_S = 0.8;
    function played() {
      try {
        var now = S.opts.clock ? S.opts.clock() : null;
        return now == null ? null : S.clock.played(now);
      } catch (e) { return null; }
    }
    // her transcript so far: each name in the order she says them, its first character's time in her voice. A name
    // she left out (her own words) goes up with the next one she does say (looked for two names ahead).
    function find(j, text, from) {
      var best = -1, len = 0;
      (marks[j].cue_en || [marks[j].label_en]).forEach(function (w) {
        w = norm(w);
        var at = w ? text.indexOf(w, from) : -1;
        if (at >= 0 && (best < 0 || at < best)) { best = at; len = w.length; }
      });
      return best < 0 ? null : [best, len];
    }
    var anyFound = false;
    function heard() {
      var c = S.clock, text = c && typeof c.text === 'string' ? c.text : '', from = 0;
      for (var j = 0; j < marks.length; j++) {
        if (found[j] < 0) {
          var hit = find(j, text, from);
          for (var ahead = 1; !hit && ahead <= 2 && j + ahead < marks.length; ahead++) {
            var later = find(j + ahead, text, from);
            if (later) hit = [later[0], 0];
          }
          if (!hit) return;
          found[j] = hit[0];
          marks[j]._len = hit[1];
          anyFound = true;
        }
        from = found[j] + marks[j]._len;
        if (said[j] == null && typeof c.charTime === 'function') {
          var t = c.charTime(found[j]);
          // (the transcript comes a word at a time spread evenly over her audio; her voice pauses at every comma of
          // the list, so a name is heard ~1 s after that even spread puts it: measured on the recorded line, 17
          // names, 0.5-2.1 s. HEARD_S puts the fade-up on her word, never ahead of it by more than the fade)
          if (isFinite(t)) said[j] = t + HEARD_S;
        }
      }
    }
    // nothing of hers to match (another language, her own words): the line's beat when its cue word was heard, and
    // where in the line the name sits. Never a beat the clock fired on time alone (4 s after the last one, long
    // before she reaches a list's later names).
    function due(j) {
      if (said[j] != null) return said[j];
      var m = marks[j], f = firedAt[m.line], c = S.clock || {};
      var lost = (c.lang && c.lang !== 'en') || (!anyFound && typeof c.text === 'string' && c.text.length > 60) || c.complete;
      if (f == null || !lost || !(c.cueAt && c.cueAt[m.line] !== undefined) && !c.complete) return null;
      var at = isNum(m.at) ? m.at : 0, c0 = isNum(cueAt[m.line]) ? cueAt[m.line] : 0;
      return f + Math.max(0, at - c0) * SW.secs(S, m.line);
    }
    function go(q) {
      if (camGo[q]) return;
      for (var e = 0; e < q; e++) if (!camGo[e]) { camGo[e] = 1; runs[e].forEach(function (j) { reveal(j); }); }
      camGo[q] = Date.now();
      head.classList.add('out');
      var v = close.views[q];
      // a name the new framing would cut at the screen's edge goes (half a word reads as a mistake)
      close.rs.forEach(function (r) {
        var sx0 = LW / 2 + v.k * (r.x0 - v.cx), sx1 = LW / 2 + v.k * (r.x1 - v.cx);
        if (sx0 < 0.01 * LW || sx1 > 0.99 * LW) S.later(300, function () { if (at === q) hide(near[r.j]); });   // (fading as it slides out)
      });
      aimAt(q, q ? 1600 : 1900);
    }
    function reveal(j) {
      if (shown[j]) return;
      shown[j] = true;
      lastShown = Date.now();
      var b = marks[j] === nx ? beam : blds[j];
      if (b) S.reveal(b);
      if (dots[j]) dots[j].classList.add('lit');
      S.later(320, function () { if (!pulled) show(near[j]); });
    }
    function pull() {
      if (pulled) return;
      pulled = true;
      // (what is next keeps its name while the camera pulls back: it was only just said)
      marks.forEach(function (m, j) { reveal(j); if (m !== nx || S.instant) hide(near[j]); });
      aimAt(null, 1700);
      head.classList.add('out', 'end');               // (out of sight while it moves to its corner)
      head.style.bottom = '';
      if (S.instant) {
        far.forEach(show);
        head.classList.remove('out');
        title.classList.add('on', 'sw-all');
        if (sub) sub.classList.add('on');
        return;
      }
      far.forEach(function (n, j) { S.later(1350 + j * 35, function () { show(n); if (marks[j] === nx) hide(near[j]); }); });
      S.later(1500, function () { head.classList.remove('out'); });
    }
    function tick() {
      if (closed || S.dead) return;
      try {
        var t = played();
        if (t != null) {
          heard();
          var nowMs = Date.now();
          for (var q = 0; q < runs.length; q++) {
            if (camGo[q]) continue;
            var d = due(runs[q][0]), last = q ? runs[q - 1][runs[q - 1].length - 1] : -1;
            var prev = q ? (shown[last] ? (lastShown - nowMs) / 1000 + t : null) : 0.6;
            if (d != null && prev != null && t >= Math.max(d - LEAD, prev + AFTER)) go(q);
            break;
          }
          for (var k = 0; k < marks.length; k++) {
            if (shown[k]) continue;
            var dk = due(k), g = runOf[k];
            if (dk == null || t < dk || !camGo[g] || nowMs < nextAt) break;
            if (runs[g][0] === k && nowMs - camGo[g] < SETTLE) break;
            reveal(k);
            nextAt = nowMs + STEP * 1000;
            break;
          }
          if (nx && shown[marks.length - 1] && !pulled) {
            var de = due(marks.length - 1);
            if (de != null && t >= de + 0.8) pull();
          }
        }
      } catch (err) {
        if (window.console) console.warn('skyline', err);
        pull();
        return;
      }
      S.later(60, tick);
    }

    return {
      beat: function (i) {
        var t = played();
        if (firedAt[i] == null) firedAt[i] = t;
        if (!started) {
          started = true;
          SW.light(S, title, 0.9);
          if (sub) { if (S.instant) sub.classList.add('on'); else S.later(500, function () { sub.classList.add('on'); }); }
          S.reveal(horizon);
          dots.forEach(function (d, j) {
            S.later(300 + Math.round(1200 * (marks[j].x - X1) / (X2 - X1)), function () { d.classList.add('on'); });
          });
          if (!S.instant) S.later(60, tick);
        }
        if (t == null && !S.instant) {
          // no clock of her voice at all: a line's names one after another on its beat
          runs.forEach(function (idx, q) {
            if (marks[idx[0]].line !== i) return;
            go(q);
            idx.forEach(function (j, n) { S.later(SETTLE + n * 850, function () { reveal(j); }); });
          });
        }
      },
      rest: function () {
        if (closed) return;
        closed = true;
        pull();
      }
    };
  }

  SW.scenes.drill = build;
  // a stack whose params carry a skyline is the developer's; any other is the run of pictures above
  SW.scenes.stack = function (S, p) { return p && p.skyline && Array.isArray(p.skyline.projects) ? skyline(S, p) : build(S, p); };
})();

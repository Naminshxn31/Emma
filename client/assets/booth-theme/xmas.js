/* =====================================================================
   EMMA'S SCAN BOOTH at Christmas -- the check-in kiosk's card, drawn
   (embassy-world-agent-preview, assets/js/xmas.js of 4 Dec 2026: "ธีมคริสมาส์มันต้องแดง ขาว เขียวไหม เพิ่มพวกซานต้า
   กวางเรนเดียร์"; owner 7 Dec, on the booth still in space, roughly: the scan pages had not changed theme to match).
   client/booth.html loads it from scripts/booth_app.py at /theme/xmas.js (THEME_FILES): nothing comes from the internet.

   Drawn only under html.xmas (booth.html's first script: 1 Dec - 6 Jan by the Bangkok date, or BOOTH_THEME); the
   colours, plates and buttons are booth.html's own style ("CHRISTMAS"). A Christmas card cut out of paper: a red sky
   with paper flakes and a full moon, two rows of pines, white hills; on the snow Santa (he waves), a reindeer, a
   snowman, the tree and its presents, Santa's sack; a garland of pine with lights, baubles and bells; now and then
   Santa's sleigh crosses the sky; the snow falls. Three layers in .scene, under every screen:
     canvas.xmas-set   the sky, the flakes, the moon, the pines, the hills, the garland: drawn once (again on a new size)
     div.xmas-cast     Santa and the others: one small <svg> each, placed by layout(), moved by booth.html's style
     canvas#xmasSky    the snow and the garland's lights, at most 30 times a second

   Where they stand is where the kiosk puts them in this same window, so check-in -> booth changes the words, not the
   picture: on the portrait panel the cast stands under the reach band (below ~70 % of the height, where nothing is
   pressed or read) and the garlands hang down the strips beside the plates; on a landscape monitor Santa and the tree
   stand in the strips beside the words and the garland hangs under the top bar. Nothing a guest reads is ever on the
   snow: the plates and the scan ring's ground are solid. Reduced motion: the card, still, and no snow.

   The kiosk's file, but for: the booth's top bar (#top), the kiosk's zoom on a big screen worked out here (its style
   is not this page's), no confetti and no start/stop (the look is decided once, when the page opens).
   ===================================================================== */
(function () {
  "use strict";
  var sky = document.getElementById("xmasSky");
  if (!sky || !sky.getContext || !document.documentElement.classList.contains("xmas")) return;
  var ctx = sky.getContext("2d");
  var set = document.createElement("canvas"), sctx = set.getContext("2d"), cast = document.createElement("div");
  if (!ctx || !sctx) return;
  set.className = "xmas-set"; cast.className = "xmas-cast";
  sky.parentNode.insertBefore(set, sky); sky.parentNode.insertBefore(cast, sky);
  var mq = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  function still() { return !!(mq && mq.matches); }
  var TAU = Math.PI * 2, CAP = 1000 / 30 - 2;
  var W = 0, H = 0, D = 1, raf = 0, lastT = 0;
  var flakes = [], bulbs = [];

  /* the paper */
  var C = { red: "#D3202C", redD: "#B0141F", deep: "#8E0E18", green: "#17794B", greenD: "#0F5E3A", pine: "#0B4A2E", snow: "#FFFFFF", shade: "#DDEBEC",
            gold: "#F7C552", goldD: "#DE9F2B", fur: "#9C5F37", furD: "#834B29", cream: "#E7BE8F", antler: "#6E4426", skin: "#F8CDAB", blush: "#F0988A", ink: "#2A1A1C", coal: "#33282B" };

  // the same card every time it is drawn: random numbers from a seed
  function rng(s) { return function () { s |= 0; s = s + 0x6D2B79F5 | 0; var t = Math.imul(s ^ s >>> 15, 1 | s); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }

  /* ── the cast: one drawing each (static markup, nothing of a guest's) ── */
  var STAR = "M0-22 4.5-4.5 22 0 4.5 4.5 0 22-4.5 4.5-22 0-4.5-4.5Z";      // the EMBASSY star of the site's icon
  function line(d, color, w, more) { return '<path d="' + d + '" fill="none" stroke="' + color + '" stroke-width="' + w + '" stroke-linecap="round" stroke-linejoin="round" ' + (more || "") + "/>"; }
  function shape(d, color, more) { return '<path d="' + d + '" fill="' + color + '" ' + (more || "") + "/>"; }
  function dot(x, y, r, color, more) { return '<circle cx="' + x + '" cy="' + y + '" r="' + r + '" fill="' + color + '" ' + (more || "") + "/>"; }
  function egg(x, y, rx, ry, color, more) { return '<ellipse cx="' + x + '" cy="' + y + '" rx="' + rx + '" ry="' + ry + '" fill="' + color + '" ' + (more || "") + "/>"; }
  function mirror(x, s) { return '<g transform="translate(' + 2 * x + ' 0) scale(-1 1)">' + s + "</g>"; }
  function svg(w, h, body) { return '<svg viewBox="0 0 ' + w + " " + h + '" xmlns="http://www.w3.org/2000/svg" aria-hidden="true" focusable="false">' + body + "</svg>"; }
  function ground(x, y, rx) { return egg(x, y, rx, rx * .1, "#0E4A4A", 'opacity=".16"'); }

  function santa() {
    var coat = "M170 196C112 196 88 262 74 388Q170 420 266 388C252 262 228 196 170 196Z";
    var hat = "M228 122C228 60 180 18 122 34C76 47 54 88 60 138C78 112 96 100 114 98L110 124Z";   // its tip falls on the side of the arm he does not wave
    var beard = "M110 138C100 150 98 172 106 188C102 204 110 218 120 222C122 238 136 248 148 246C156 258 184 258 192 246C204 248 218 238 220 222C230 218 238 204 234 188C242 172 240 150 230 138C222 168 204 176 170 176C136 176 118 168 110 138Z";
    return svg(340, 470,
      '<clipPath id="xsLeft"><rect width="170" height="470"/></clipPath>' + ground(170, 456, 118) +
      // legs, boots
      shape("M112 380h50v50h-50zM178 380h50v50h-50z", C.redD) +
      shape("M108 418h56v40h-70c-8 0-9-11-3-16 9-7 16-8 17-24z", C.coal) + shape("M232 418h-56v40h70c8 0 9-11 3-16-9-7-16-8-17-24z", C.ink) +
      line("M112 418h48M180 418h48", C.snow, 15) +
      // the arm on his belt side, behind the coat's edge
      line("M112 232C84 256 72 284 82 314", C.redD, 46) +
      // the coat, its fold
      '<clipPath id="xsCoat"><path d="' + coat + '"/></clipPath>' + shape(coat, C.red) + '<rect x="170" y="180" width="110" height="240" fill="' + C.redD + '" clip-path="url(#xsCoat)"/>' +
      line("M170 250V392", C.snow, 24) + line("M78 388Q170 418 262 388", C.shade, 30) + line("M78 388Q170 418 262 388", C.snow, 30, 'clip-path="url(#xsLeft)"') +
      // belt
      '<g clip-path="url(#xsCoat)">' + line("M70 318Q170 346 270 318", C.ink, 26, 'stroke-linecap="butt"') + "</g>" +
      '<rect x="147" y="314" width="46" height="36" rx="8" fill="none" stroke="' + C.gold + '" stroke-width="9"/>' +
      // his left hand, on the belt
      line("M112 236C88 258 78 282 86 306", C.red, 44) + line("M74 312L104 300", C.snow, 20) + dot(96, 324, 22, C.green) + egg(112, 314, 9, 12, C.green, 'transform="rotate(-40 112 314)"') +
      // the waving arm (the style swings it at the shoulder)
      '<g class="xa__wave">' + line("M228 236C264 232 286 206 292 172", C.redD, 46) + line("M276 160L310 168", C.snow, 22) + dot(298, 132, 24, C.greenD) + egg(276, 136, 9, 14, C.greenD, 'transform="rotate(-38 276 136)"') + "</g>" +
      // head
      egg(170, 152, 58, 52, C.skin) + shape("M170 100a58 52 0 0 1 0 104z", "#EDB892") +
      dot(106, 152, 11, C.skin) + dot(234, 152, 11, "#EDB892") +
      dot(132, 160, 12, C.blush, 'opacity=".75"') + dot(208, 160, 12, C.blush, 'opacity=".75"') +
      shape(beard, C.snow) + '<clipPath id="xsBeard"><path d="' + beard + '"/></clipPath><rect x="170" y="130" width="80" height="140" fill="' + C.shade + '" clip-path="url(#xsBeard)"/>' +
      egg(170, 190, 13, 9, "#A51520") + egg(170, 194, 8, 4, "#F08A84") +
      // moustache, nose, eyes
      shape("M170 168C158 158 136 162 122 182C142 194 162 190 170 178Z", C.snow) + shape("M170 168C182 158 204 162 218 182C198 194 178 190 170 178Z", "#EEF5F5") +
      egg(170, 160, 14, 12, "#EF8F7E") + egg(165, 156, 4, 3, "#FFD3C6") +
      '<g class="xa__blink">' + dot(147, 142, 6, C.ink) + dot(193, 142, 6, C.ink) + dot(149, 140, 2, "#fff") + dot(195, 140, 2, "#fff") + "</g>" +
      line("M136 126Q146 119 156 125", C.snow, 8) + line("M184 125Q194 119 204 126", C.snow, 8) +
      // hat
      shape(hat, C.red) + '<clipPath id="xsHat"><path d="' + hat + '"/></clipPath><rect x="170" y="20" width="80" height="110" fill="' + C.redD + '" clip-path="url(#xsHat)"/>' +
      shape("M114 98C124 78 142 66 160 62C138 72 124 90 118 112Z", "#8E0E18", 'opacity=".45"') +
      line("M112 120Q170 92 228 120", C.shade, 32) + line("M112 120Q170 92 228 120", C.snow, 32, 'clip-path="url(#xsLeft)"') +
      dot(60, 146, 21, C.snow) + shape("M60 125a21 21 0 0 1 0 42z", C.shade));
  }

  function deer() {
    var antler = line("M126 92C114 62 88 52 72 18", C.antler, 12) + line("M103 62C84 64 66 58 54 42", C.antler, 10) + line("M86 40C88 26 94 18 104 12", C.antler, 10);
    var head = "M150 84C112 84 98 112 106 146C112 172 118 204 150 204C182 204 188 172 194 146C202 112 188 84 150 84Z";
    var body = "M150 214C96 214 88 276 98 344Q150 372 202 344C212 276 204 214 150 214Z";
    return svg(300, 470,
      ground(150, 456, 92) +
      line("M134 350V440M170 350V440", C.furD, 22) +
      line("M112 330V438", C.fur, 26) + line("M188 330V438", C.furD, 26) +
      line("M112 440v8M134 442v6", C.ink, 26) + line("M188 440v8M170 442v6", C.ink, 26) +
      shape("M206 276C226 268 238 250 232 236C216 236 204 250 202 268Z", C.snow) +
      shape(body, C.fur) + shape("M150 214C204 214 212 276 202 344Q176 358 150 358Z", C.furD) +
      egg(150, 300, 30, 46, C.cream) + shape("M150 254a30 46 0 0 1 0 92z", "#D6A878") +
      '<g class="xa__nod">' +
        antler + mirror(150, antler) +
        // a string of lights over the antlers
        line("M72 34Q100 86 150 74Q200 86 228 34", C.pine, 4) + dot(86, 56, 8, C.gold) + dot(116, 76, 8, "#fff") + dot(150, 75, 8, C.red) + dot(184, 76, 8, "#fff") + dot(214, 56, 8, C.gold) +
        shape("M110 116C82 96 58 100 48 116C62 136 90 138 110 130Z", C.fur) + shape("M100 118C84 108 68 108 60 116C70 126 88 128 102 126Z", "#EDB0A0") +
        shape("M190 116C218 96 242 100 252 116C238 136 210 138 190 130Z", C.furD) + shape("M200 118C216 108 232 108 240 116C230 126 212 128 198 126Z", "#E09C8C") +
        shape(head, C.fur) + shape("M150 84C188 84 202 112 194 146C188 172 182 204 150 204Z", C.furD) +
        shape("M132 92C140 80 160 80 168 92C164 106 158 112 150 112C142 112 136 106 132 92Z", "#B97A4C") +
        egg(150, 178, 35, 27, C.cream) + shape("M150 151a35 27 0 0 1 0 54z", "#D6A878") +
        '<g class="xa__blink">' + dot(126, 138, 8, C.ink) + dot(174, 138, 8, C.ink) + dot(129, 135, 2.6, "#fff") + dot(177, 135, 2.6, "#fff") + "</g>" +
        egg(150, 164, 17, 13, C.red) + egg(144, 159, 5, 3.4, "#FFB9B4") + line("M136 186Q150 197 164 186", "#7A4526", 4) +
      "</g>" +
      // the scarf
      shape("M96 206C92 222 94 236 100 244Q150 264 200 244C206 236 208 222 204 206Q150 230 96 206Z", C.green) + shape("M150 218Q180 217 204 206C208 222 206 236 200 244Q176 254 150 254Z", C.greenD) +
      line("M120 217L117 248M180 217L183 248M150 220V252", C.snow, 9, 'stroke-linecap="butt"') +
      shape("M106 238L96 316L134 320L136 244Z", C.green) + line("M102 270L135 273M99 294L134 298", C.snow, 9, 'stroke-linecap="butt"') + line("M101 318v12M110 319v12M119 320v12M128 320v12", C.green, 5));
  }

  function snowman() {
    function ball(x, y, r) { return dot(x, y, r, C.snow) + shape("M" + x + " " + (y - r) + "a" + r + " " + r + " 0 0 1 0 " + 2 * r + "z", C.shade); }
    return svg(260, 400,
      ground(130, 388, 92) +
      line("M66 214L22 176M36 188L20 196M36 188L34 168", C.antler, 7) + line("M194 214L240 182M224 193L242 202M224 193L228 172", C.antler, 7) +
      ball(130, 306, 80) + ball(130, 208, 60) + ball(130, 120, 46) +
      dot(130, 200, 6, C.ink) + dot(130, 226, 6, C.ink) + dot(130, 290, 7, C.ink) +
      dot(113, 112, 5.5, C.ink) + dot(149, 112, 5.5, C.ink) + dot(102, 128, 8, C.blush, 'opacity=".55"') + dot(160, 128, 8, C.blush, 'opacity=".55"') +
      shape("M128 118L176 132L128 134Z", "#EF8A35") + line("M112 142Q130 156 146 144", C.ink, 4) +
      shape("M88 152Q130 178 172 152L176 172Q130 200 84 172Z", C.red) + shape("M130 166Q154 164 172 152L176 172Q156 186 130 187Z", C.redD) + shape("M146 176L150 246L178 242L170 172Z", C.red) +
      line("M148 200L174 196M149 222L176 218", C.snow, 8, 'stroke-linecap="butt"') + line("M106 163L102 182M154 163L158 182", C.snow, 8, 'stroke-linecap="butt"') +
      egg(130, 80, 58, 10, C.ink) + shape("M94 20h72l-4 60h-64z", C.coal) + shape("M130 20h36l-4 60h-32z", C.ink) + shape("M96 56h68l-1.6 18h-64.8z", C.red) +
      shape("M150 58C140 44 126 48 124 56C132 66 142 66 150 58Z", C.green) + shape("M150 58C160 44 174 48 176 56C168 66 158 66 150 58Z", C.green) + dot(150, 60, 6, "#FF5A5F"));
  }

  function present(x, y, w, h, box, boxD, rib) {     // x, y: its foot's middle
    var l = x - w / 2, t = y - h, rw = Math.max(8, w * .16);
    return '<rect x="' + l + '" y="' + t + '" width="' + w + '" height="' + h + '" rx="4" fill="' + box + '"/><rect x="' + x + '" y="' + t + '" width="' + w / 2 + '" height="' + h + '" rx="4" fill="' + boxD + '"/>' +
      '<rect x="' + (x - rw / 2) + '" y="' + t + '" width="' + rw + '" height="' + h + '" fill="' + rib + '"/>' +
      '<rect x="' + (l - 5) + '" y="' + (t - 4) + '" width="' + (w + 10) + '" height="' + Math.max(14, h * .2) + '" rx="4" fill="' + box + '"/><rect x="' + x + '" y="' + (t - 4) + '" width="' + (w / 2 + 5) + '" height="' + Math.max(14, h * .2) + '" rx="4" fill="' + boxD + '"/>' +
      '<rect x="' + (x - rw / 2) + '" y="' + (t - 4) + '" width="' + rw + '" height="' + Math.max(14, h * .2) + '" fill="' + rib + '"/>' +
      '<g transform="translate(' + x + " " + (t - 4) + ") scale(" + (w / 100).toFixed(3) + ')">' +
        shape("M0 0C-12-34-46-38-48-18C-49-2-22 2 0 0Z", rib) + shape("M0 0C12-34 46-38 48-18C49-2 22 2 0 0Z", rib) + shape("M-4-3C-14-22-34-26-36-16C-36-8-20-3-4-3ZM4-3C14-22 34-26 36-16C36-8 20-3 4-3Z", "#000", 'opacity=".14"') + dot(0, -3, 9, rib) + "</g>";
  }
  function cane(x, y, s, flip) {
    var d = "M0 0V-96C0-134 52-134 52-98V-86";
    return '<g transform="translate(' + x + " " + y + ") scale(" + (flip ? -s : s) + " " + s + ') rotate(6)">' + line(d, C.snow, 20) + line(d, C.red, 20, 'style="stroke-linecap:butt" stroke-dasharray="13 15" stroke-dashoffset="-6"') + "</g>";
  }
  function presents() {
    return svg(330, 220, ground(165, 208, 150) + cane(44, 206, 1.15, false) +
      present(120, 208, 96, 92, C.green, C.greenD, C.snow) + present(226, 208, 124, 108, C.red, C.redD, C.snow) + present(168, 212, 74, 54, C.snow, C.shade, C.red) + present(236, 104, 70, 46, C.snow, C.shade, C.green) + cane(300, 208, .95, false));
  }
  function sack() {       // Santa's sack of toys
    return svg(230, 300, ground(115, 288, 92) + present(84, 96, 62, 56, C.red, C.redD, C.snow) + present(146, 92, 56, 48, C.snow, C.shade, C.green) + cane(112, 106, .7, true) +
      shape("M62 92C20 140 4 220 26 270Q115 304 204 270C226 220 210 140 168 92Z", C.green) + shape("M115 92H168C210 140 226 220 204 270Q160 287 115 287Z", C.greenD) +
      line("M58 92Q115 112 172 92", C.snow, 18) + line("M52 112Q115 134 178 112", C.gold, 7) +
      '<g transform="translate(115 204) scale(1.7)">' + shape(STAR, C.snow) + "</g>");
  }

  function tree() {
    var tiers = [[70, 212, 92, 5], [146, 330, 136, 6], [246, 452, 174, 7], [358, 578, 208, 8]], x = 230, s = "", i;
    function tier(t) {
      var top = t[0], bot = t[1], half = t[2], n = t[3], step = 2 * half / n, edge = "", k;
      for (k = 0; k < n; k++) edge += "q" + (-step / 2).toFixed(1) + " 26 " + (-step).toFixed(1) + " 0";
      var sides = "M" + x + " " + top + "C" + (x + half * .2) + " " + (top + (bot - top) * .5) + " " + (x + half * .62) + " " + (bot - 30) + " " + (x + half) + " " + bot;
      var d = sides + edge + "C" + (x - half * .62) + " " + (bot - 30) + " " + (x - half * .2) + " " + (top + (bot - top) * .5) + " " + x + " " + top + "Z";
      return { d: d, edge: "M" + (x + half) + " " + bot + edge };
    }
    s += ground(x, 676, 150) + shape("M204 560h52v60h-52z", C.antler) +
      shape("M166 604h128l-14 72h-100z", C.red) + shape("M230 604h64l-14 72h-50z", C.redD) + line("M170 612h120", C.snow, 20);
    for (i = tiers.length - 1; i >= 0; i--) {
      var T = tier(tiers[i]), id = "xtT" + i, t = tiers[i];
      s += '<clipPath id="' + id + '"><path d="' + T.d + '"/></clipPath>' + shape(T.d, i % 2 ? C.green : "#1A8452") +
        '<rect x="' + x + '" y="' + t[0] + '" width="230" height="' + (t[1] - t[0] + 40) + '" fill="#053A22" opacity=".3" clip-path="url(#' + id + ')"/>' +
        line(T.edge, C.snow, 11) +
        // a swag of beads across the tier
        '<g clip-path="url(#' + id + ')">' + line("M" + (x - t[2]) + " " + (t[0] + (t[1] - t[0]) * .52) + "Q" + (x - 6) + " " + (t[1] + 6) + " " + (x + t[2]) + " " + (t[0] + (t[1] - t[0]) * .46), C.gold, 6, 'stroke-dasharray="0.1 12"') + "</g>";
    }
    var B = [[206, 168, 12, C.red], [252, 182, 11, C.snow], [172, 286, 14, C.snow], [230, 272, 14, C.red], [292, 292, 13, C.gold], [140, 408, 16, C.red], [204, 392, 15, C.gold], [268, 404, 16, C.snow], [326, 416, 14, C.red],
             [104, 532, 17, C.gold], [168, 520, 17, C.snow], [236, 534, 18, C.red], [304, 518, 16, C.gold], [358, 538, 16, C.snow]];
    B.forEach(function (b) {
      s += '<rect x="' + (b[0] - 3) + '" y="' + (b[1] - b[2] - 5) + '" width="6" height="7" fill="' + C.goldD + '"/>' + dot(b[0], b[1], b[2], b[3]) +
        shape("M" + b[0] + " " + (b[1] - b[2]) + "a" + b[2] + " " + b[2] + " 0 0 1 0 " + 2 * b[2] + "z", "#000", 'opacity=".13"') + dot(b[0] - b[2] * .35, b[1] - b[2] * .35, b[2] * .24, "#fff", 'opacity=".85"');
    });
    // small lights, in three groups that take turns (the style)
    var L = [[196, 200], [238, 152], [270, 206], [150, 316], [206, 304], [262, 318], [318, 322], [118, 438], [176, 432], [236, 434], [298, 440], [350, 440], [78, 566], [138, 560], [204, 566], [270, 562], [332, 568], [382, 562]];
    [0, 1, 2].forEach(function (g) {
      s += '<g class="xa__lights xa__lights--' + g + '">';
      L.forEach(function (p, j) { if (j % 3 === g) s += dot(p[0], p[1], 11, "#FFE9A8", 'opacity=".35"') + dot(p[0], p[1], 5, "#FFF6D6"); });
      s += "</g>";
    });
    s += '<radialGradient id="xtHalo"><stop offset="0" stop-color="#FFE9A8" stop-opacity=".85"/><stop offset="1" stop-color="#FFE9A8" stop-opacity="0"/></radialGradient><g transform="translate(230 52)"><circle r="78" fill="url(#xtHalo)"/><g transform="scale(1.9)">' + shape(STAR, C.gold) + shape("M0-22 4.5-4.5 22 0 4.5 4.5 0 22Z", C.goldD) + "</g></g>";
    return svg(460, 690, s);
  }

  function sleigh() {
    var P = "#FFF6EC";
    function runner(dx, dy) {
      return '<g class="xa__gallop" style="animation-delay:' + (-(dx % 170) / 400).toFixed(2) + 's"><g transform="translate(' + dx + " " + dy + ')">' +
        shape("M22 62C20 46 40 40 62 42C78 43 88 38 94 26L100 14L114 20C112 40 106 58 92 68C74 80 26 82 22 62Z", P) +
        shape("M98 16C102 6 114 4 122 10L138 22C142 27 136 33 130 31L108 28Z", P) + shape("M100 10L88 4L98 18Z", P) +
        line("M106 6C102-8 92-12 82-14M98-7C100-16 104-20 110-22M112 6C114-6 110-14 106-20", P, 3.6) +
        line("M88 66C102 66 110 74 124 66L132 72M80 70C90 84 104 82 112 94", P, 6) + line("M32 66C20 70 14 80 2 84M40 72C32 84 24 86 18 98", P, 6) + line("M22 54L14 46", P, 6) + "</g></g>";
    }
    return svg(900, 210,
      line("M214 104C330 92 420 74 500 78S700 46 822 56", P, 2.4, 'opacity=".75"') +
      runner(300, 62) + runner(440, 44) + runner(580, 34) + runner(720, 20) +
      // the sleigh and Santa in it
      shape("M34 78C20 60 34 44 50 54C62 62 58 84 72 98C96 108 130 106 152 104C172 102 184 84 206 88C222 92 222 112 208 112C200 140 176 152 148 152H92C58 152 44 112 34 78Z", P) +
      line("M62 178H196C224 178 236 162 228 148M86 152V178M160 152V178", P, 6) +
      shape("M66 92C50 60 62 34 88 36C106 38 112 62 108 94Z", P, 'opacity=".82"') +
      shape("M108 102C104 72 118 56 138 58C158 60 164 80 162 102Z", P) + dot(142, 46, 15, P) + shape("M128 42C128 22 150 14 160 26L156 40Z", P) + shape("M132 34C124 22 112 22 104 30C114 30 122 36 128 44Z", P) + dot(104, 32, 6, P) +
      line("M150 74C168 72 180 78 196 84", P, 10) + line("M150 70C160 56 172 50 184 40", P, 9));
  }

  var CAST = { sleigh: [sleigh, 900, 210], tree: [tree, 460, 690], snowman: [snowman, 260, 400], sack: [sack, 230, 300], santa: [santa, 340, 470], deer: [deer, 300, 470], presents: [presents, 330, 220] };
  cast.innerHTML = Object.keys(CAST).map(function (k) { return '<div class="xa xa--' + k + '">' + CAST[k][0]() + "</div>"; }).join("");
  // an actor: its middle x, its foot y, its height (null = not on this screen)
  function put(name, x, y, h) {
    var el = cast.querySelector(".xa--" + name); if (!el) return;
    el.hidden = x == null; if (el.hidden) return;
    var w = h * CAST[name][1] / CAST[name][2];
    el.style.width = w.toFixed(1) + "px"; el.style.height = h.toFixed(1) + "px";
    el.style.left = (x - w / 2).toFixed(1) + "px"; el.style.top = (y - h).toFixed(1) + "px";
  }

  /* ── where everything stands (the kiosk's places in the same window) ── */
  var L = null;
  // a full moon behind Santa: his red coat on the red sky needs the white
  function moonAt(x, y, h) { L.moon = { x: x + h * .03, y: y - h * .62, r: h * .5 }; }
  // The kiosk's zoom on a big screen on its side (kiosk-xmas.css: 1.18 from 1800 x 1010, 1.36 from 2300 x 1150): its
  // words grow, so its free strips -- and where Santa and the tree stand in them -- are narrower. The same here.
  function kioskZoom() {
    function at(q) { return !!(window.matchMedia && window.matchMedia(q).matches); }
    return at("(min-width: 2300px) and (min-height: 1150px) and (min-aspect-ratio: 5/4)") ? 1.36
         : at("(min-width: 1800px) and (min-height: 1010px) and (min-aspect-ratio: 5/4)") ? 1.18 : 1;
  }
  function layout() {
    var portrait = H > W * 1.1, bar = document.getElementById("top"), barH = bar ? bar.offsetHeight : 68;
    var side = (W - Math.min(1080 * kioskZoom(), W - 80)) / 2;          // the free strip beside the kiosk's words (1080 wide)
    L = { portrait: portrait, barH: barH, side: side, wide: !portrait && side >= 200 };
    var k;
    if (portrait) {
      // the booth's panel: the rest zone, under the reach band and every row a screen has
      k = Math.min(H * .25, W * .46); L.hill = H * .872; L.unit = k / 480;
      var y = H * .962;
      put("tree", W * .83, y - k * .06, k * 1.04);
      put("snowman", W * .1, y + k * .015, k * .55);
      put("sack", W * .25, y - k * .03, k * .48);
      put("santa", W * .395, y, k * .9);
      put("deer", W * .612, y - k * .02, k * .84);
      put("presents", W * .83, y + k * .045, k * .27);
      put("sleigh", 0, H * .705 + k * .1, Math.min(W * .105, H * .07));
      moonAt(W * .395, y, k * .9);
    } else if (L.wide) {
      // a wide screen: Santa in the strip on the left, the tree in the one on the right, the rest along the foot
      k = Math.min(H * .7, side * 1.42); L.hill = H * .845; L.unit = Math.min(H, side * 2.4) / 900;
      var f = H * .955, foot = Math.min(H * .25, side * .7);
      put("tree", W - side * .43, f - H * .012, k);
      put("presents", W - side * .3, f + H * .018, k * .23);
      put("santa", side * .58, f, Math.min(H * .48, side * 1.02));
      put("sack", side * .16, f - H * .008, Math.min(H * .27, side * .58));
      put("deer", W - side * .8, f + H * .006, Math.min(H * .33, side * .74));
      put("snowman", side * 1.2, f - H * .02, foot * .76);
      put("sleigh", 0, H * .27, H * .085);
      moonAt(side * .58, f, Math.min(H * .48, side * 1.02));
    } else {
      // a small screen on its side (a laptop, Parsec): small, along the foot
      k = Math.min(H * .25, W * .16); L.hill = H * .88; L.unit = k / 300;
      var g = H * .972;
      put("tree", W * .925, g - k * .06, k * 1.3);
      put("presents", W * .915, g + k * .02, k * .34);
      put("santa", W * .062, g, k);
      put("sack", W * .125, g - k * .05, k * .5);
      put("deer", W * .205, g - k * .02, k * .8);
      put("snowman", W * .475, g - k * .08, k * .72);
      put("sleigh", 0, barH + H * .13, H * .08);
      moonAt(W * .062, g, k);
    }
  }

  /* ── the card itself: drawn once ── */
  function paperFlake(g, x, y, r, rot) {     // a six-armed snowflake, as strokes
    g.save(); g.translate(x, y); g.rotate(rot); g.beginPath();
    for (var i = 0; i < 6; i++) {
      g.rotate(TAU / 6); g.moveTo(0, 0); g.lineTo(0, -r);
      g.moveTo(0, -r * .5); g.lineTo(r * .24, -r * .74); g.moveTo(0, -r * .5); g.lineTo(-r * .24, -r * .74);
      g.moveTo(0, -r * .74); g.lineTo(r * .15, -r * .9); g.moveTo(0, -r * .74); g.lineTo(-r * .15, -r * .9);
    }
    g.stroke(); g.restore();
  }
  function pine(g, x, base, h, left, right, snow) {
    var n = 4, half = h * .3, i, pass;
    g.fillStyle = C.antler; g.fillRect(x - h * .025, base - h * .1, h * .05, h * .12);
    for (i = n - 1; i >= 0; i--) {
      var top = base - h + h * .19 * i, bot = base - h * .08 - h * .205 * (n - 1 - i), w = half * (.46 + .54 * i / (n - 1));
      for (pass = 0; pass < 2; pass++) {
        var s = pass ? 1 : -1;
        g.fillStyle = pass ? right : left;
        g.beginPath(); g.moveTo(x, top); g.quadraticCurveTo(x + s * w * .34, bot - (bot - top) * .3, x + s * w, bot); g.quadraticCurveTo(x + s * w * .5, bot + h * .022, x, bot + h * .012); g.closePath(); g.fill();
      }
      if (snow) {
        g.strokeStyle = snow; g.lineWidth = Math.max(2, h * .016); g.lineCap = "round";
        g.beginPath(); g.moveTo(x - w, bot); g.quadraticCurveTo(x - w * .5, bot + h * .022, x, bot + h * .012); g.quadraticCurveTo(x + w * .5, bot + h * .022, x + w, bot); g.stroke();
      }
    }
  }
  function hill(g, y, amp, waves, phase, color, shadow) {
    g.save(); g.shadowColor = "rgba(60,8,14," + shadow + ")"; g.shadowBlur = 26 * D; g.shadowOffsetY = -5 * D;
    g.fillStyle = color; g.beginPath(); g.moveTo(-40, H + 40);
    for (var x = -40; x <= W + 40; x += 12) g.lineTo(x, y + Math.sin(x / W * waves * TAU + phase) * amp + Math.sin(x / W * waves * 2.3 * TAU + phase * 2) * amp * .3);
    g.lineTo(W + 40, H + 40); g.closePath(); g.fill(); g.restore();
  }
  function bell(g, x, y, s) {
    g.save(); g.translate(x, y); g.scale(s, s);
    [-1, 1].forEach(function (d) {
      g.save(); g.rotate(d * -.38); g.translate(d * 9, 4);
      g.fillStyle = C.gold; g.beginPath(); g.moveTo(0, 0); g.bezierCurveTo(-13, 2, -11, 22, -18, 32); g.lineTo(18, 32); g.bezierCurveTo(11, 22, 13, 2, 0, 0); g.fill();
      g.fillStyle = C.goldD; g.beginPath(); g.moveTo(0, 0); g.bezierCurveTo(13, 2, 11, 22, 18, 32); g.lineTo(0, 32); g.fill();
      g.beginPath(); g.arc(0, 35, 5, 0, TAU); g.fill(); g.restore();
    });
    g.restore();
  }
  function bow(g, x, y, s) {
    g.save(); g.translate(x, y); g.scale(s, s);
    [-1, 1].forEach(function (d) {
      g.save(); g.scale(d, 1);
      g.fillStyle = d < 0 ? "#FFFFFF" : C.shade;
      g.beginPath(); g.moveTo(2, 4); g.lineTo(24, 42); g.lineTo(12, 40); g.lineTo(6, 48); g.lineTo(-2, 6); g.fill();
      g.beginPath(); g.moveTo(0, 0); g.bezierCurveTo(14, -26, 44, -26, 44, -6); g.bezierCurveTo(44, 14, 18, 14, 0, 4); g.fill();
      g.strokeStyle = C.red; g.lineWidth = 3.4; g.beginPath(); g.moveTo(7, -1); g.bezierCurveTo(18, -16, 35, -17, 36, -6); g.bezierCurveTo(36, 5, 20, 7, 7, 2); g.stroke();
      g.restore();
    });
    g.fillStyle = C.red; g.beginPath(); g.arc(0, 1, 8, 0, TAU); g.fill(); g.restore();
  }
  // pine needles along a line pinned up every so often and sagging between; its lights (bulbs: drawn on the live canvas),
  // baubles, and a bow with bells at each pin. `turn` (the portrait panel's, hanging down a side): where a point of it is.
  function garland(g, y, len, k, sagAt, turn) {
    var r = rng(11), n = Math.max(1, Math.round(len / (430 * k))), span = len / n, sag = sagAt * k, i, x, u, j;
    var greens = ["#0B4A2E", "#0F5E3A", "#17794B", "#23935E"];
    function at(x) { u = (x / span) % 1; return y + sag * 4 * u * (1 - u); }
    for (j = 0; j < 4; j++) {
      g.strokeStyle = greens[j]; g.lineWidth = 2.3 * k; g.lineCap = "round"; g.beginPath();
      for (x = turn ? 0 : -20; x < len + (turn ? 0 : 20); x += 2.6 * k) {
        var a = r() * TAU, l = (9 + r() * 13) * k * (1 - j * .1), cy = at(Math.max(0, x)) + (r() - .5) * 9 * k;
        g.moveTo(x, cy); g.lineTo(x + Math.cos(a) * l, cy + Math.sin(a) * l * .9);
      }
      g.stroke();
    }
    var cols = ["gold", "white", "red"], m = Math.round(len / (44 * k));
    for (i = 0; i <= m; i++) {
      x = (i + .5) * len / (m + 1); var p = { x: x, y: at(x) + (i % 2 ? 7 : -4) * k }; if (turn) p = turn(p.x, p.y);
      bulbs.push({ x: p.x, y: p.y, c: cols[i % 3], ph: i * 2.1, s: k });
    }
    for (i = 0; i < n; i++) {     // two baubles on each swag: white and gold (red ones were lost on the red sky)
      [.32, .68].forEach(function (q, w) {
        x = (i + q) * span; var by = at(x) + (turn ? 0 : 26 * k), br = 11 * k, gold = (i + w) % 2;
        if (!turn) { g.strokeStyle = C.gold; g.lineWidth = 1.6 * k; g.beginPath(); g.moveTo(x, by - 22 * k); g.lineTo(x, by - br); g.stroke(); }
        g.fillStyle = gold ? C.gold : "#fff"; g.beginPath(); g.arc(x, by, br, 0, TAU); g.fill();
        g.fillStyle = gold ? C.goldD : C.shade; g.beginPath(); g.arc(x, by, br, turn ? TAU / 2 : -TAU / 4, turn ? TAU : TAU / 4); g.fill();
        if (!turn) { g.fillStyle = C.goldD; g.fillRect(x - 3 * k, by - br - 4 * k, 6 * k, 5 * k); }
        else { g.fillStyle = C.red; g.beginPath(); g.arc(x, by, br * .34, 0, TAU); g.fill(); }
      });
    }
    for (i = turn ? 1 : 0; i <= n; i++) {
      g.save(); g.translate(i * span, y + (turn ? 0 : 10 * k)); if (turn) g.rotate(-TAU / 4);
      bell(g, 0, 0, (turn ? .62 : .95) * k); bow(g, 0, (turn ? 0 : -2) * k, (turn ? .62 : .95) * k); g.restore();
    }
  }
  function paint() {
    var g = sctx, r = rng(7), i, x;
    g.setTransform(D, 0, 0, D, 0, 0); g.clearRect(0, 0, W, H);
    var bg = g.createRadialGradient(W / 2, H * .34, 0, W / 2, H * .34, Math.max(W, H) * .78);
    bg.addColorStop(0, "#CB1F2C"); bg.addColorStop(.5, "#BE1824"); bg.addColorStop(1, "#8F0D17");
    g.fillStyle = bg; g.fillRect(0, 0, W, H);
    // paper flakes pressed into the sky
    g.strokeStyle = "rgba(255,255,255,.085)"; g.lineCap = "round";
    var count = Math.round(W * H / 62000);
    for (i = 0; i < count; i++) { var fr = 12 + r() * 32; g.lineWidth = Math.max(1.4, fr * .06); paperFlake(g, r() * W, r() * L.hill * .96, fr, r() * 1.05); }

    var m = L.moon, glow = g.createRadialGradient(m.x, m.y, m.r * .9, m.x, m.y, m.r * 1.7);
    glow.addColorStop(0, "rgba(255,240,222,.34)"); glow.addColorStop(1, "rgba(255,240,222,0)");
    g.fillStyle = glow; g.beginPath(); g.arc(m.x, m.y, m.r * 1.7, 0, TAU); g.fill();
    g.fillStyle = "#FFF4E6"; g.beginPath(); g.arc(m.x, m.y, m.r, 0, TAU); g.fill();
    g.fillStyle = "#F6E3D0"; [[-.46, -.4, .13], [.3, -.62, .09], [.55, -.2, .15], [-.68, .1, .08], [.1, -.82, .05]].forEach(function (q) { g.beginPath(); g.arc(m.x + q[0] * m.r, m.y + q[1] * m.r, q[2] * m.r, 0, TAU); g.fill(); });

    // the wood: two rows of pines behind the first hills, snow on the near row
    var u = L.unit, base = L.hill, ph = (L.portrait ? 250 : L.wide ? 330 : 190) * u;
    var step = ph * .36;
    for (x = -step * .3, i = 0; x < W + step; x += step * (.8 + r() * .5), i++) pine(g, x, base + 12 * u, ph * (.6 + r() * .34), "#7E0C15", "#720911", null);
    hill(g, base - 14 * u, 13 * u, 1.5, .6, "#F6DCDA", .3);
    for (x = step * .2, i = 0; x < W + step; x += step * (1 + r() * .9), i++) pine(g, x, base + 22 * u, ph * (.42 + r() * .36), i % 2 ? C.green : C.greenD, i % 2 ? C.greenD : C.pine, "#FFFFFF");
    hill(g, base + 14 * u, 15 * u, 1.2, 2.4, "#EAF3F3", .22);
    hill(g, base + (H - base) * .36, 12 * u, 1, 4.4, "#FFFFFF", .13);
    bulbs = [];
    if (!L.portrait) garland(g, L.barH + 2, W, H < 860 ? .62 : Math.min(1.25, H / 1000), 34);
    else if (W >= 600) {          // the portrait panel: the plates reach the top bar, so the garlands hang down the two free strips beside them
      var gk = W / 1080, len = H * .655 - L.barH;
      [0, 1].forEach(function (right) {
        g.save(); g.translate(right ? W - 30 * gk : 30 * gk, L.barH); g.rotate(TAU / 4);
        garland(g, 0, len, .92 * gk, 7, function (x, y) { return { x: (right ? W - 30 * gk : 30 * gk) - y, y: L.barH + x }; });
        g.restore();
      });
    }
  }

  /* ── what moves: the snow and the garland's lights ── */
  function sprite(rgb, core) {
    var s = 64, k = document.createElement("canvas"); k.width = k.height = s;
    var g = k.getContext("2d"), r = g.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2);
    r.addColorStop(0, "rgba(255,255,255,1)"); r.addColorStop(core, "rgba(" + rgb + ",.98)"); r.addColorStop(Math.min(.9, core + .16), "rgba(" + rgb + ",.34)"); r.addColorStop(1, "rgba(" + rgb + ",0)");
    g.fillStyle = r; g.fillRect(0, 0, s, s); return k;
  }
  function crystal() {
    var s = 64, k = document.createElement("canvas"); k.width = k.height = s; var g = k.getContext("2d");
    g.strokeStyle = "#fff"; g.lineWidth = 4; g.lineCap = "round"; paperFlake(g, s / 2, s / 2, 28, 0); return k;
  }
  var SP = { gold: sprite("255,208,96", .2), white: sprite("255,246,226", .2), red: sprite("255,92,84", .2), snow: sprite("255,255,255", .42), crystal: crystal() };

  function flake(f, anywhere) {
    var near = Math.random();
    f.x = Math.random() * W; f.y = anywhere ? Math.random() * H : -10 - Math.random() * 40; f.star = near > .84;
    f.r = f.star ? 4 + near * 6 : 2 + near * 4; f.a = f.star ? .55 : .35 + near * .5; f.v = 16 + near * 34; f.sw = 6 + Math.random() * 16;
    f.ph = Math.random() * TAU; f.fq = .3 + Math.random() * .5; f.rot = Math.random() * TAU; f.vr = (Math.random() - .5) * .8;
    return f;
  }
  function seed() {
    flakes = [];
    var n = Math.min(130, Math.round(W * H / 17000));
    for (var i = 0; i < n; i++) flakes.push(flake({}, true));
  }
  function size() {
    var w = sky.clientWidth || window.innerWidth, h = sky.clientHeight || window.innerHeight;
    if (w === W && h === H) return false;
    W = w; H = h; D = Math.min(2, window.devicePixelRatio || 1);
    var d = Math.min(1.25, D);                    // the snow is soft: fewer pixels to clear 30 times a second
    sky.width = Math.round(W * d); sky.height = Math.round(H * d); sky._d = d;
    set.width = Math.round(W * D); set.height = Math.round(H * D);
    return true;
  }
  function stage() { layout(); paint(); seed(); }

  function draw(t, dt) {
    var moving = !still(), i, f, d;
    ctx.setTransform(sky._d, 0, 0, sky._d, 0, 0); ctx.globalAlpha = 1; ctx.clearRect(0, 0, W, H);
    // the garland's lights take turns
    for (i = 0; i < bulbs.length; i++) {
      var b = bulbs[i], on = moving ? .62 + .38 * Math.sin(t * 1.7 + b.ph) : .9; d = (24 + 8 * on) * b.s;
      ctx.globalAlpha = Math.min(1, .45 + .55 * on); ctx.drawImage(SP[b.c], b.x - d / 2, b.y - d / 2, d, d);
    }
    if (moving) {
      for (i = 0; i < flakes.length; i++) {
        f = flakes[i];
        f.y += dt * f.v; f.x += Math.sin(t * f.fq + f.ph) * f.sw * dt; f.rot += f.vr * dt;
        if (f.y > H + 14) flake(f, false);
        if (f.x < -14) f.x = W + 14; else if (f.x > W + 14) f.x = -14;
        ctx.globalAlpha = f.a; d = f.r * 2;
        if (f.star) { ctx.save(); ctx.translate(f.x, f.y); ctx.rotate(f.rot); ctx.drawImage(SP.crystal, -d / 2, -d / 2, d, d); ctx.restore(); }
        else ctx.drawImage(SP.snow, f.x - d / 2, f.y - d / 2, d, d);
      }
    }
    ctx.globalAlpha = 1;
  }

  function frame(now) {
    raf = requestAnimationFrame(frame);
    if (lastT && now - lastT < CAP) return;
    var dt = lastT ? Math.min(.1, (now - lastT) / 1000) : 1 / 30; lastT = now;
    draw(now / 1000, dt);
  }
  function run() { cancelAnimationFrame(raf); if (still()) draw(0, 0); else { lastT = 0; raf = requestAnimationFrame(frame); } }

  window.addEventListener("resize", function () { if (size()) stage(); if (still()) draw(0, 0); });
  if (mq && mq.addEventListener) mq.addEventListener("change", run);
  // Chrome can keep the page's height from a layout taken during a screen's entrance (it rises 12 px) when nothing lays
  // the page out after it: measured on a 1920 x 1080 window, the welcome opened scrollable by 5-12 px until the next
  // status poll. The space sky's late earth picture always laid it out again; this card has no picture. So as each
  // entrance ends, the page is laid out once more -- a min-height under the body's own height, then none: nothing moves.
  document.addEventListener("animationend", function (e) {
    if (e.animationName !== "screenIn") return;
    var b = document.body, was = b.style.minHeight;
    b.style.minHeight = "1px"; void b.offsetHeight; b.style.minHeight = was;
  });
  size(); stage(); run();
})();

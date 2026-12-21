/* The music under the logo on the hall's screen (owner 30 Nov ~21:15: "ตอนเราเชื่อมจอเวลาเปิดโลโก้ให้เปิดเพลงในไฟล์นี้ด้วยได้ไหม
   C:\Users\Lenovo\Desktop\videoplayback (1).mp4 แล้วก็ให้มันหยุดตอน emma เริ่ม หรือเพิ่มปุ่มเปิดปิดเพลงมา").
   The file is the OWNER's, on the hall laptop's desktop: its agent serves it to this machine's own page (app/room_agent.py
   /hall-music; a video file = its sound track only). The robot says when (app/hall_music.py, hooked in app/face_mirror.py):
   on with the cards page's "เปิดจอใหญ่", "ขึ้นโลโก้" and "เปิดเพลง"; off the moment her voice starts -- and a line of the
   script, a slide, the debut, the red stop, "ปิดเพลง". This page plays it only WHILE THE SHOW RESTS (html.mirror-rest: the
   logo, or the event's backdrop, is what the hall sees) and only on the event's show screen (html.mirror-show-only, ?show=1
   -- no other page ever rests: it says `not_show` instead of waiting for ever). Anything that takes the rest down takes the
   music with it, at once. Looped (a waiting screen); from its start each time it is turned on; never louder than LEVEL. A
   press while her voice still sounds comes with `after_ms`: it starts when her voice is over, never over her. On a screen
   that plays sound aloud only (voice-preview.html loads this at the first message, there).
     HallMusic.message({on, why, src, after_ms})   the server's word (src: the laptop's /hall-music)
     HallMusic.lost() / .found()                   the robot's socket gone / back
     HallMusic.state()   'off' | 'waiting' (on: the show not at rest, or her voice still on) | 'loading' | 'playing' |
                         'no_sound' (a picture-only file) | 'not_show' | 'blocked' | 'unavailable' (no file on the laptop, or
                         one this browser cannot play) -- the alive beat carries it to the cards page */
(function () {
  'use strict';
  var SRC = /^https?:\/\/[A-Za-z0-9.-]+:\d{1,5}\/hall-music$/;
  // under the walk's music (0.64 with its loudness evened): an unknown download, so a little lower
  var LEVEL = 0.55, FADE_IN_MS = 1500, FADE_OUT_MS = 800, FADE_QUICK_MS = 150, STEP_MS = 50;
  // the robot gone this long = nobody can turn it off from the cards page: it stops (the hall is not left with it for ever)
  var LOST_MS = 120000;
  // this long after it starts playing, a file whose sound track decoded nothing is said to have none (`no_sound`)
  var NO_SOUND_CHECK_MS = 3000;
  // her voice's end is waited for at most this long (app/hall_music.py HOLD_MAX_S)
  var HOLD_MAX_MS = 120000;
  var el = null, src = null, want = false, playing = false, status = 'off', fade = null, lostT = null, quick = false,
      holdUntil = 0, holdT = null;
  // the cards page's "เสียงเพลง − / +" (owner 30 Nov ~23:20; app/hall_music.py volume): LEVEL until the server says
  var level = LEVEL, LEVEL_MS = 300;
  function setLevel(v) {
    if (typeof v !== 'number' || !(v > 0) || v > 1) return;
    level = v;
    // (playing and not on its way down: there at once, a short glide -- never up over her voice: a halt is not `playing`)
    if (el && playing) rampTo(level, LEVEL_MS);
  }

  function root() { return document.documentElement; }
  function resting() { return !!root() && root().classList.contains('mirror-rest'); }
  function showScreen() { return !!root() && root().classList.contains('mirror-show-only'); }
  function stopFade() { if (fade) { clearInterval(fade); fade = null; } }
  function rampTo(to, ms, then) {
    stopFade();
    if (!el) return;
    var a = el, from = a.volume, steps = Math.max(1, Math.round(ms / STEP_MS)), k = 0;
    fade = setInterval(function () {
      k += 1;
      try { a.volume = Math.max(0, Math.min(1, from + (to - from) * (k / steps))); } catch (e) { /* gone */ }
      if (k >= steps) { stopFade(); if (then) then(); }
    }, STEP_MS);
  }
  // the element gone NOW, silent, whatever it was doing (review 30 Nov: a new address while it played left the old one
  // playing for good -- its fade, the only thing that would have paused it, was cancelled by the new start)
  function drop() {
    stopFade();
    playing = false;
    if (!el) return;
    var a = el;
    el = null;
    try { a.volume = 0; a.pause(); a.removeAttribute('src'); a.load(); } catch (e) { /* gone */ }
  }
  function element() {
    if (el && el.getAttribute('data-src') === src) return el;
    drop();
    el = new Audio();
    el.loop = true;
    el.preload = 'auto';
    el.volume = 0;
    el.setAttribute('data-src', src);
    var a = el;
    a.addEventListener('playing', function () {
      if (a !== el || !playing || status === 'no_sound') return;
      status = 'playing';
      // a video file with no sound track plays on, silent (a "videoplayback" download is often the picture alone -- the
      // owner's was 1,067 MB): nothing of it decoded as sound after a few seconds of it = say so, not "playing"
      setTimeout(function () {
        if (a === el && playing && status === 'playing' && typeof a.webkitAudioDecodedByteCount === 'number'
            && a.currentTime > 1 && a.webkitAudioDecodedByteCount === 0) status = 'no_sound';
      }, NO_SOUND_CHECK_MS);
    });
    a.addEventListener('waiting', function () { if (a === el && playing && status !== 'no_sound') status = 'loading'; });
    // a 404 (no file on the laptop) and a file this browser cannot play look the same here: either way nothing sounds
    a.addEventListener('error', function () { if (a !== el) return; playing = false; status = 'unavailable'; stopFade(); });
    a.src = src;
    return a;
  }
  function start() {
    var a = element();
    if (status === 'unavailable' && a.error) return;
    playing = true;
    status = 'loading';
    stopFade();
    a.volume = 0;
    var p;
    try { p = a.play(); } catch (e) { status = 'blocked'; playing = false; return; }
    var up = function () { if (playing && a === el) rampTo(level, FADE_IN_MS); };
    if (p && typeof p.then === 'function') {
      p.then(up, function (e) {
        // (paused before it began -- her voice, the rest's end: halt() has said what is; review 30 Nov, it said "no file")
        if ((e && e.name === 'AbortError') || a !== el) return;
        playing = false;
        // (autoplay refused: the kiosk is launched with no-user-gesture-required, a screen opened by hand may not be)
        status = e && e.name === 'NotAllowedError' ? 'blocked' : 'unavailable';
      });
    } else up();
  }
  function halt(ms) {
    if (!el || !playing) { playing = false; return; }
    playing = false;
    var a = el;
    rampTo(0, ms, function () { try { a.pause(); } catch (e) { /* gone */ } });
  }
  function update() {
    clearTimeout(holdT);
    holdT = null;
    var held = holdUntil > Date.now();
    var go = want && !!src && showScreen() && resting() && !held;
    if (go && !playing) start();
    else if (!go && playing) halt(quick ? FADE_QUICK_MS : FADE_OUT_MS);
    if (!want) status = 'off';
    else if (!src) status = 'unavailable';
    else if (!showScreen()) status = 'not_show';
    else if (!go && status !== 'unavailable') status = 'waiting';
    if (want && held) holdT = setTimeout(update, holdUntil - Date.now() + 20);
  }
  function message(m) {
    if (!m || typeof m !== 'object') return;
    if (m.type === 'mirror_music_level') { setLevel(m.level); return; }
    if (typeof m.level === 'number') level = m.level > 0 && m.level <= 1 ? m.level : level;
    var on = m.on === true && typeof m.src === 'string' && SRC.test(m.src);
    if (on && m.src !== src) { drop(); src = m.src; status = 'loading'; }
    if (on && !want) {
      // turned on again: from the top (a socket back from a blink says `on` again -- not a new start: `want` is still on)
      if (status === 'unavailable') status = 'loading';
      if (el && el.error) drop();                          // (asked again: the laptop may have the file now)
      if (el && !playing) { try { el.currentTime = 0; } catch (e) { /* not loaded */ } }
    }
    // her voice still sounding at the press: from its end (the server's clock of it, at most HOLD_MAX_MS)
    if (on) holdUntil = typeof m.after_ms === 'number' && m.after_ms > 0 ? Date.now() + Math.min(m.after_ms, HOLD_MAX_MS) : 0;
    // her voice (`why` "voice") cuts it short; the rest's own end, a button, a line fade it
    quick = !on && m.why === 'voice';
    want = on;
    update();
  }
  function lost() {
    clearTimeout(lostT);
    lostT = setTimeout(function () { want = false; quick = false; update(); }, LOST_MS);
  }
  function found() { clearTimeout(lostT); lostT = null; }
  if (typeof window.MutationObserver === 'function') {
    new window.MutationObserver(function () { quick = false; update(); })
      .observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
  }
  window.HallMusic = {
    message: message, lost: lost, found: found, state: function () { return status; },
    // (read-only, for the tests and devtools)
    debug: function () { return el ? { volume: el.volume, paused: el.paused, at: el.currentTime, level: level } : null; }
  };
})();

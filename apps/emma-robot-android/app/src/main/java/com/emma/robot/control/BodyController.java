package com.emma.robot.control;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;

import org.json.JSONObject;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * The one owner of a voice/page gesture on the arm (§2c). The camera
 * greeting, a voice gesture and the rest before a walk all go through here,
 * so there is ONE lock on the arm -- before this the greeting had its own
 * `greetingPending` and nothing stopped a second writer joining it.
 *
 * Threads (§2b): arm work runs on MainActivity's `io` (connect, gestures,
 * rest-before-run). A stop never waits on `io`: it sets the latch and voids
 * every timer on the CALLING thread, then calls stopAll() on its own
 * `body-stopper` thread. `io` is a single thread that also runs driveLoop and
 * a ~5 s arm connect; a stop queued behind those would arrive seconds late.
 * Every task that was queued on `io` before a stop re-checks the generation,
 * the latch and the nav state before it moves anything.
 */
final class BodyController {
    interface Host {
        /** Activity resumed AND the window has focus. */
        boolean foreground();
        boolean operatorVisible();
        /** null, "navigating" or "nav_unknown" (NavLauncher.bodyBlock). */
        String navBlock();
        /** Free the CH340 from the vendor app and connect; throws when the
         *  arm board is not there. Runs on io. */
        void ensureArm() throws Exception;
        /** Something the page or the SafetyBar shows changed (any thread). */
        void changed();
        /** This is Emma Event or Emma Ceremony (EmmaFace.playsPageant): the two builds that play
         *  the pageant (Pageant.java, owner 9 Nov: "ท่านี้จะใช้เฉพาะโหมดนี้"; 23 Nov: "ช่วงพิธีอยู่แอปพิธี
         *  ทั้งหมด" -- the debut is the ceremony's first step, waved in the ceremony app). */
        boolean pageantApp();
    }

    static final String PREFS = "emma_body_nav";
    static final String PREF_ENABLED = "body_enabled";
    static final String PREF_ALLOW_DIRECTION_KNOWN = "allow_direction_known";
    static final String PREF_VOICE_CHANNELS = "voice_channels";

    private static final String TAG = "EmmaBody";
    private static final Object TIMERS = new Object();   // token: one removeCallbacks voids them all
    /** Review #3: a second #STOP this long after the first. The vendor SDK
     *  writes every serial command on a NEW thread with no lock, so a group
     *  command issued a moment before the STOP can reach the board after it;
     *  the repeat cancels a group that overtook the first. */
    static final long STOP_REPEAT_MS = 180L;
    /** Review #13: slack on a frame gesture's own length before the watchdog
     *  calls it lost. */
    static final long FRAMES_WATCHDOG_SLACK_MS = 3000L;

    private final ArmController arm;
    private final ExecutorService io;
    private final Host host;
    private final SharedPreferences prefs;
    private final BodyPoseStore poses;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService bodyStopper = Executors.newSingleThreadExecutor(
            runnable -> new Thread(runnable, "body-stopper"));
    /** Bumped by every stop/halt: a timer or a queued task carrying an older
     *  value is void ("after an explicit stop NOTHING may move on a timer"). */
    private final AtomicInteger generation = new AtomicInteger();
    /** Review #3: the final generation check and the arm command it guards
     *  happen under this lock, and every stop bumps the generation under it.
     *  Before, play() checked stale(gen) on io and only then sent the command:
     *  a stop landing in between was acknowledged ("stopped", SafetyBar gone)
     *  and the whole gesture still played. The arm calls inside do not block
     *  (the SDK spawns its write; frames are queued on the pose thread), so a
     *  stop waits microseconds at most and never waits on io. Lock order:
     *  armGate, then this -- nothing holding `this` takes armGate. */
    private final Object armGate = new Object();
    private final AtomicBoolean busy = new AtomicBoolean(false);
    /** One per gesture: a timer keyed only on the generation would also fire
     *  during the NEXT gesture (a stop is the only thing that bumps it). */
    private final AtomicInteger attempts = new AtomicInteger();
    private final ArrayDeque<Long> starts = new ArrayDeque<>();
    /** Starts of speech gestures, their own per-minute cap. */
    private final ArrayDeque<Long> speechStarts = new ArrayDeque<>();

    private volatile long latchedUntil = 0L;
    /** Every stop() that set the latch, counted (sibling takeover, 24 Nov: see liftLatchTo). */
    private final AtomicInteger latchSets = new AtomicInteger();
    private volatile long lastEnd = -BodyGestures.COOLDOWN_MS;
    /** The last pageant start (Pageant.MIN_GAP_MS). */
    private long lastPageantAt = -Pageant.MIN_GAP_MS;
    /** When the pageant's frames went to the board (elapsedRealtime; 0 = not yet): an end inside
     *  the first raise frame is group 99, not our lowering (pageantLower). */
    private volatile long pageantPlayAt = 0L;
    /** Groups move joints nobody can read back; app start knows nothing either. */
    private volatile boolean headKnown = false;

    // ---- the head look (HeadLook; owner 31 Oct) -- its own lock: held only
    // for these fields and the gate check, never while waiting on the arm
    // (armGate may take it inside, never the other way round) ----
    private static final Object LOOK_TIMER = new Object();
    private final Object lookLock = new Object();
    /** The last look's move, for HeadLook.position. moveValid=false after
     *  anything that moved the head without saying where to (a group, a rest,
     *  a head gesture, a stop mid-move, a failed write). */
    private boolean moveValid = false;
    private boolean moveFromKnown = false;
    private int moveFromPan = HeadLook.CENTRE;
    private int moveFromTilt = HeadLook.CENTRE;
    private int moveToPan = HeadLook.CENTRE;
    private int moveToTilt = HeadLook.CENTRE;
    private long moveStart = 0L;
    private int moveMs = 0;
    private long lastLookAt = -HeadLook.IDLE_CENTRE_MS;
    /** Only the newest queued look may reach the board: io is shared with the
     *  gestures, and a backlog of old looks would swing the head back. */
    private final AtomicInteger lookSeq = new AtomicInteger();
    /** idle | running | holding | lowering | rest_return. "holding" = a speech
     *  gesture's frames ended with the arm out, waiting for her next beat
     *  (SPEECH_REST_AFTER_MS) before group 99; busy is free in it. "lowering" =
     *  the handshake's slow frame down before its group 99 (lowerThenRest);
     *  busy is held, and it reads as rest_return everywhere. */
    private volatile String phase = "idle";
    private volatile String active = null;
    private volatile boolean groupRunning = false;
    private volatile boolean groupAgfSeen = false;
    private volatile int groupHoldMs = 0;
    private volatile CountDownLatch restAgf = null;
    private int seq = 0;
    private JSONObject last = null;

    BodyController(Context context, ArmController arm, ExecutorService io, Host host) {
        this.arm = arm;
        this.io = io;
        this.host = host;
        this.prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        this.poses = new BodyPoseStore(context);
    }

    // ---- robot-side switches (operator screen only) ---------------------------

    /** Gestures by voice: ON unless the operator turned them off (owner,
     *  13 Oct: "ท่าทางให้ emma สั่งการไม่ได้หรอ ... ทำเลย"). A robot that never
     *  touched the switch used to read it as off, so "ขอจับมือ" reached the
     *  model and the arm never moved. The operator screen's switch still turns
     *  it off and that choice is kept; walking (NavLauncher nav_enabled) stays
     *  OFF by default. Every other gate -- foreground, operator screen, stop
     *  latch, walking, cooldown, the server's heard guard -- is unchanged. */
    boolean enabled() {
        return prefs.getBoolean(PREF_ENABLED, true);
    }

    boolean allowDirectionKnown() {
        return prefs.getBoolean(PREF_ALLOW_DIRECTION_KNOWN, false);
    }

    void setEnabled(boolean value) {
        prefs.edit().putBoolean(PREF_ENABLED, value).apply();
        host.changed();
    }

    void setAllowDirectionKnown(boolean value) {
        prefs.edit().putBoolean(PREF_ALLOW_DIRECTION_KNOWN, value).apply();
        host.changed();
    }

    Set<Integer> voiceChannels() {
        LinkedHashSet<Integer> out = new LinkedHashSet<>();
        String stored = prefs.getString(PREF_VOICE_CHANNELS, null);
        if (stored == null) {
            for (int channel : BodyGestures.DEFAULT_VOICE_CHANNELS) out.add(channel);
            return out;
        }
        for (String part : stored.split(",")) {
            try {
                int channel = Integer.parseInt(part.trim());
                if (channel >= 1 && channel <= 20) out.add(channel);
            } catch (NumberFormatException ignored) {
                // a hand-edited pref is read as what it says, never "fixed"
            }
        }
        return out;
    }

    void setVoiceChannel(int channel, boolean allowed) {
        Set<Integer> channels = voiceChannels();
        if (allowed) channels.add(channel);
        else channels.remove(channel);
        StringBuilder joined = new StringBuilder();
        for (int each : channels) {
            if (joined.length() > 0) joined.append(',');
            joined.append(each);
        }
        prefs.edit().putString(PREF_VOICE_CHANNELS, joined.toString()).apply();
        host.changed();
    }

    // ---- what the page reads (UI thread, cached state only) -------------------

    String effectiveStatus(String id) {
        return BodyGestures.effectiveStatus(id, poses.has(id));
    }

    String list() {
        try {
            JSONObject gestures = new JSONObject();
            for (String id : BodyGestures.IDS) {
                String status = effectiveStatus(id);
                if (status != null) gestures.put(id, status);
            }
            JSONObject caps = new JSONObject()
                    .put("enabled", enabled())
                    .put("allow_direction_known", allowDirectionKnown())
                    .put("gestures", gestures)
                    .put("speech", true)          // this build plays emma-body:<id>:speech
                    .put("look", true)            // and emma-body:look:<pan>:<tilt> (HeadLook)
                    .put("volume", true)          // and emma-face:volume:* (MainActivity.volume, 22 Dec 2026)
                    .put("pageant", host.pageantApp());  // and emma-body:pageant:event (Pageant): Event + Ceremony
            if (host.pageantApp()) {
                // The pageant's timing from its own frames (PageantTiming; review 24 Nov: no version
                // handshake -- a server timed for 23 Nov's 4.0 s raise with the 6.9 s one started her
                // line in its first frame). Its own try: a failure only leaves the fields out (the server
                // then times it as the old APK, the longer wait), never the caps' gestures.
                try {
                    caps.put("pageant_v", PageantTiming.VERSION)
                            .put("pageant_lead_ms", PageantTiming.leadMs())
                            .put("pageant_two_sides_ms", PageantTiming.twoSidesMs());
                } catch (Exception e) {
                    Log.w(TAG, "pageant timing left out of the caps", e);
                }
            }
            return caps.toString();
        } catch (Exception e) {
            return "{\"enabled\":false,\"allow_direction_known\":false,\"gestures\":{}}";
        }
    }

    synchronized String status() {
        try {
            return new JSONObject()
                    .put("seq", seq)
                    .put("state", stateName(SystemClock.elapsedRealtime()))
                    .put("active", active == null ? JSONObject.NULL : active)
                    .put("last", last == null ? JSONObject.NULL : last)
                    .toString();
        } catch (Exception e) {
            return "{\"seq\":0,\"state\":\"idle\",\"active\":null,\"last\":null}";
        }
    }

    private String stateName(long now) {
        if (latched(now)) return "latched";
        // holding: the arm is still out -- reported as running, never idle
        if ("running".equals(phase) || "holding".equals(phase)) return "running";
        if ("rest_return".equals(phase) || "lowering".equals(phase)) return "rest_return";
        if (now - lastEnd < BodyGestures.COOLDOWN_MS) return "cooldown";
        return "idle";
    }

    boolean latched() {
        return latched(SystemClock.elapsedRealtime());
    }

    private boolean latched(long now) {
        return now < latchedUntil;
    }

    boolean busy() {
        return busy.get();
    }

    /** For the SafetyBar: something on the arm is moving or returning. */
    boolean moving() {
        return !"idle".equals(phase);
    }

    void clearLatch() {
        latchedUntil = 0L;
        host.changed();
    }

    /** When the latch runs out (elapsedRealtime), and how many stops have set it: what
     *  MainActivity keeps at a foreground loss, to tell later that no other stop came since. */
    long latchUntil() {
        return latchedUntil;
    }

    int latchSets() {
        return latchSets.get();
    }

    /** MainActivity's sibling takeover only (24 Nov 2026: `am start` of Emma Ceremony paused Emma
     *  Event, whose pause latched arm and walk for 60 s, and the server read that latch on Event's
     *  still-open status link and refused the ceremony's opening until Event was force-stopped).
     *  Lowers the latch back to `until` -- what it was before the pause, so a B pressed earlier
     *  still runs out at its own time -- and never raises it. The stop itself stands: the
     *  generation stays voided, nothing that was cancelled comes back. */
    void liftLatchTo(long until) {
        if (until < latchedUntil) latchedUntil = until;
    }

    // ---- requests ----------------------------------------------------------------

    /** emma-body:<id> from the trusted page (the server relayed move_body).
     *  "Accepted" means queued after the cheap gates passed (§2b); the
     *  definitive outcome arrives as status. */
    synchronized String request(String id) {
        if (!BodyGestures.known(id) || "stop".equals(id)) return ack(false, id, "bad_request", null, -1);
        long now = SystemClock.elapsedRealtime();
        String status = effectiveStatus(id);
        List<BodyGestures.Frame> frames = framesFor(id);
        String reason = BodyGestures.refusal(enabled(), host.operatorVisible(), host.foreground(),
                host.navBlock(), latched(now), status, allowDirectionKnown(), busy.get(),
                now - lastEnd < BodyGestures.COOLDOWN_MS, rateLimited(now));
        if (reason == null && frames != null
                && BodyGestures.checkFrames(frames, voiceChannels()) != null) {
            // the clamps are re-checked at play time, not only at save: an
            // allow-list narrowed after a save makes the gesture unplayable
            reason = "needs_mapping";
        }
        if (reason != null) return ack(false, id, reason, status, -1);
        if (!busy.compareAndSet(false, true)) return ack(false, id, "busy", status, -1);
        // A speech beat holding the arm out frees busy (review 8 Dec): its pending rest found the
        // phase "running" and did nothing, and a head gesture's frames rest nothing -- the arm stayed
        // out until her next beat. Since 8 Dec every head gesture is verified, so a guest's
        // "ส่ายหน้า" right after she spoke reached this. The gesture takes the rest over.
        boolean armOut = "holding".equals(phase);
        if (armOut) ui.removeCallbacksAndMessages(TIMERS);
        int est = begin(id, now, false, armOut);
        return ack(true, id, null, status, est);
    }

    /** emma-body:<id>:speech -- her arm while she talks (owner 15 Oct), sent
     *  by the server timed to her voice, never by a guest. Every gate of a
     *  voice gesture holds (switch, operator screen, foreground, walking,
     *  stop latch, mapping, busy, the clamps and allow-list) except the 3 s
     *  cooldown, which made each gesture wait out the previous one's rest;
     *  speech gestures have their own per-minute cap instead. Its frames end
     *  in "holding", not in group 99: the next beat starts from where the arm
     *  is, and the rest comes once, SPEECH_REST_AFTER_MS after the last. */
    synchronized String requestSpeech(String id) {
        if (!BodyGestures.speechCapable(id)) return ack(false, id, "bad_request", null, -1);
        long now = SystemClock.elapsedRealtime();
        String status = effectiveStatus(id);
        List<BodyGestures.Frame> frames = framesFor(id);
        String reason = BodyGestures.refusal(enabled(), host.operatorVisible(), host.foreground(),
                host.navBlock(), latched(now), status, allowDirectionKnown(), busy.get(),
                false, speechRateLimited(now));
        if (reason == null && (frames == null || !BodyGestures.restAfter(frames)
                || BodyGestures.checkFrames(frames, voiceChannels()) != null)) {
            reason = "needs_mapping";
        }
        if (reason != null) return ack(false, id, reason, status, -1);
        if (!busy.compareAndSet(false, true)) return ack(false, id, "busy", status, -1);
        // her next beat: the pending rest of the previous one is void (the
        // only timer a holding arm has; its frames' watchdog is spent)
        if ("holding".equals(phase)) ui.removeCallbacksAndMessages(TIMERS);
        int est = begin(id, now, true);
        return ack(true, id, null, status, est);
    }

    // ---- the pageant (Pageant.java; owner 9 Nov 2026) ---------------------------------------

    /** emma-body:pageant:event from the trusted page: the Emma Event debut's beauty-queen wave,
     *  sent by the server's scene (app/event_pageant.py), never by a guest's words. The one gesture
     *  the app plays while the server walks the base (owner 9 Nov: "โบกไปด้วยระหว่างเดิน ... ท่านี้
     *  จะใช้เฉพาะโหมดนี้แก้กฏได้"), so only in the Emma Event app. Every other gate of a gesture holds:
     *  the switch, the operator screen, foreground, a walk THIS app runs (emma_nav / drive_route --
     *  the server's own walk is the one the pageant is for), the stop latch, busy; plus its own gap
     *  between starts. No status mapping: it is compiled in, checked again at play time. */
    synchronized String requestPageant() {
        if (!host.pageantApp()) return ack(false, "pageant", "not_event_app", null, -1);
        long now = SystemClock.elapsedRealtime();
        // busy unless the arm is IDLE: a speech beat "holding" frees busy with its arm still out, and
        // the pageant over it never moves those channels -- the held arm stayed out under the wave
        // until group 99 (review 9 Nov). The server asks again while busy.
        String reason = BodyGestures.refusal(enabled(), host.operatorVisible(), host.foreground(),
                host.navBlock(), latched(now), BodyGestures.VERIFIED, false,
                busy.get() || !"idle".equals(phase), now - lastPageantAt < Pageant.MIN_GAP_MS, false);
        if (reason == null && Pageant.check(Pageant.sequence()) != null) reason = "needs_mapping";
        if (reason != null) return ack(false, "pageant", reason, null, -1);
        if (!busy.compareAndSet(false, true)) return ack(false, "pageant", "busy", null, -1);
        lastPageantAt = now;
        pageantPlayAt = 0L;
        attempts.incrementAndGet();
        starts.addLast(now);
        phase = "running";
        active = "pageant";
        // its "started" is recorded when the frames go (playPageant, after the arm connect), not here
        final int gen = generation.get();
        final List<BodyGestures.Frame> frames = Pageant.sequence();
        host.changed();
        io.execute(() -> playPageant(gen, frames));
        return ack(true, "pageant", null, null, BodyGestures.totalMs(frames) + Pageant.LOWER_MS);
    }

    /** emma-body:pageant_end:event: the hand comes down now (her line is over, the walk ended
     *  short, the next scene). Slowly, then group 99 -- never a stop: a stop is the red button's,
     *  and it freezes the arm where it is. The ack's est_ms is the server's answer to "is a pageant
     *  still up": null = none (nothing to do), a number = coming down (just now, or already --
     *  its lowering or group 99), so a walk about to rest the arm asks again. */
    String endPageant() {
        final int gen;
        synchronized (this) {
            if (!host.pageantApp()) return ack(false, "pageant_end", "not_event_app", null, -1);
            if (!"pageant".equals(active)) return ack(true, "pageant_end", null, null, -1);
            if (!"running".equals(phase)) return ack(true, "pageant_end", null, null, Pageant.LOWER_MS);
            gen = generation.get();
        }
        pageantLower(gen, "server");
        return ack(true, "pageant_end", null, null, Pageant.LOWER_MS);
    }

    /** On io: the raise and the waving sides as one frame run; its end (MAX_MS) lowers it. */
    private void playPageant(int gen, List<BodyGestures.Frame> frames) {
        if (stale(gen)) return;
        try {
            host.ensureArm();
        } catch (Exception e) {
            Log.e(TAG, "arm connect failed for the pageant", e);
            finish(gen, "failed", "arm_unavailable");
            return;
        }
        String bad = Pageant.check(frames);
        if (bad != null) {
            Log.w(TAG, "pageant refused at play time: " + bad);
            finish(gen, "failed", "needs_mapping");
            return;
        }
        // "started" now, after the arm connect -- the server counts the standing pageant's minimum
        // (app/event_pageant.MIN_STANDING_S, 0.6 s over two sides) from it, and a cold connect (the
        // first press after the app starts: the vendor app's force-stop alone may take up to
        // RootShell.TIMEOUT_MS) once ate a side when it was recorded at the request (review 10 Nov)
        synchronized (this) {
            if (stale(gen)) return;
            // Review 23 Nov: an end that came while ensureArm was connecting (the server's pageant_end:
            // her line short, the next scene) found pageantPlayAt 0 and already queued group 99 behind
            // us (pageantLower) -- the run is over: no "started", no frames after it.
            if (!"running".equals(phase) || !"pageant".equals(active)) return;
            record("pageant", "started", null);
        }
        host.changed();
        ArrayList<ArmController.PoseFrame> run = new ArrayList<>();
        for (BodyGestures.Frame frame : frames) run.add(new ArmController.PoseFrame(frame.targets, frame.durationMs));
        final int attempt = attempts.get();
        // the backstop, as for any frame run (review #13): a run that never reports still comes down
        later(gen, () -> {
            if (attempt == attempts.get() && "running".equals(phase) && "pageant".equals(active)) {
                pageantLower(gen, "watchdog");
            }
        }, BodyGestures.totalMs(frames) + FRAMES_WATCHDOG_SLACK_MS);
        try {
            synchronized (armGate) {
                if (stale(gen)) return;
                // and again here, next to the command (review 23 Nov): an end between "started" and
                // now has its group 99 queued on io behind this task -- F1 must not go out ahead of
                // it. An end after this check is the raise's own case: pageantLower reads
                // pageantPlayAt as 0 or < RAISE_MS and its group 99 (io, armGate) comes after these
                // frames and ends them.
                if (!"running".equals(phase) || !"pageant".equals(active)) return;
                headKnown = false;
                headLost();                  // the pageant owns the head (headBusy)
                pageantPlayAt = SystemClock.elapsedRealtime();
                arm.playFrames(run, () -> gen == generation.get() && !latched(),
                        () -> pageantLower(gen, "max_ms"), () -> {
                            Log.w(TAG, "pageant: arm board lost mid-run");
                            finish(gen, "failed", "arm_unavailable");
                        });
            }
            stopIfOvertaken(gen);
            Log.i(TAG, "pageant: " + frames.size() + " frames, " + BodyGestures.totalMs(frames) + " ms");
        } catch (Exception e) {
            Log.e(TAG, "pageant failed", e);
            finish(gen, "failed", "arm_unavailable");
        }
    }

    /** The pageant's way down: one slow frame of ours (Pageant.lower: the hand, the elbow and the
     *  head back), then group 99 -- the handshake's lowerThenRest, for this pose. Its frame run
     *  replaces the waving one on the board's pose thread (a newer run ends the older at once).
     *  Once only: whoever comes first (the server's end, the run's own end, the watchdog) moves
     *  the phase to "lowering" and the others find it gone. */
    private void pageantLower(int gen, String why) {
        final BodyGestures.Frame down = Pageant.lower();
        synchronized (this) {
            if (gen != generation.get() || !"running".equals(phase) || !"pageant".equals(active)) return;
            if (host.operatorVisible()) {          // the operator owns the arm now
                finish(gen, "stopped", "operator_screen");
                return;
            }
            phase = "lowering";
        }
        host.changed();
        long played = pageantPlayAt;
        if (played == 0L || SystemClock.elapsedRealtime() - played < Pageant.RAISE_MS) {
            // Still in the first raise frame (review 10 Nov): ch5 is travelling OUT from its rest, far
            // below 1300, and our lowering frame's 1300 would carry the arm on out to ~45 deg -- and a
            // frame without ch5 would not stop the board's own move there. Only group 99 (resetHome,
            // which also ends the frame run) takes every channel's target back; the arm is still
            // near its rest, so the vendor's speed is no swing.
            restReturn(gen, "pageant " + why + " during the raise -- group 99", "lowering");
            return;
        }
        later(gen, () -> restReturn(gen, "pageant " + why + ", lowering overran", "lowering"),
                down.durationMs + FRAMES_WATCHDOG_SLACK_MS);
        final ArrayList<ArmController.PoseFrame> frames = new ArrayList<>();
        frames.add(new ArmController.PoseFrame(down.targets, down.durationMs));
        io.execute(() -> {
            try {
                synchronized (armGate) {
                    if (gen != generation.get() || latched()) return;
                    if (!"lowering".equals(phase)) return;     // its backstop already rested it
                    arm.playFrames(frames, () -> gen == generation.get() && !latched(),
                            () -> later(gen, () -> restReturn(gen, "pageant " + why + ", lowered", "lowering"),
                                    BodyGestures.REST_AFTER_FRAMES_MS), () -> {
                                Log.w(TAG, "pageant lowering: arm board lost mid-run");
                                finish(gen, "failed", "arm_unavailable");
                            });
                }
                stopIfOvertaken(gen);
                Log.i(TAG, "pageant lowering (" + why + ")");
            } catch (Exception e) {
                Log.e(TAG, "pageant lowering failed", e);
                restReturn(gen, "pageant " + why + ", lowering failed", "lowering");
            }
        });
    }

    /** The legacy `emma-arm:greet:6` (camera greeter). MainActivity has
     *  already checked the gates it always had (foreground, focus, not the
     *  operator screen); it now also shares the arm's one lock, and never
     *  starts while the robot walks or a stop latch holds -- an arm swung out
     *  in a doorway is the reason the walk rests it first. Not gated on
     *  body_enabled: the greeting predates that switch and is keyed by the
     *  server's ROBOT_ARM_* flags, so the robot's behaviour on pull is the same. */
    synchronized void greet() {
        long now = SystemClock.elapsedRealtime();
        if (latched(now) || host.navBlock() != null) return;
        if (!busy.compareAndSet(false, true)) return;
        begin("handshake", now, false);
    }

    // ---- the head toward a person (HeadLook) -------------------------------------

    /** emma-body:look:<pan>:<tilt> from the trusted page: the server's camera
     *  loop (app/head_follow.py), about once a second during a call -- never a
     *  guest's words. The voice gestures' gates hold (switch, operator screen,
     *  foreground, walking, stop latch), plus the arm being in a group or in a
     *  gesture that moves the head itself. "Accepted" = queued; nothing here
     *  waits on the board. */
    String look(int pan, int tilt) {
        if (!HeadLook.valid(pan, tilt)) return lookAck(false, "bad_request", -1);
        long now = SystemClock.elapsedRealtime();
        int toPan = HeadLook.panPulse(pan);
        int toTilt = HeadLook.tiltPulse(tilt);
        // every input read OUTSIDE lookLock: it guards two fields, never a call out
        String nav = host.navBlock();
        String gate = HeadLook.refusal(enabled(), host.operatorVisible(), host.foreground(), nav,
                latched(now), headBusy(), false, HeadLook.walkSafe(nav, toPan, toTilt));
        String reason = gate;
        synchronized (lookLock) {
            if (reason == null && now - lastLookAt < HeadLook.minGapMs(nav)) reason = "too_soon";
            if (reason == null) lastLookAt = now;
        }
        if (reason != null) return lookAck(false, reason, -1);
        // how long the move will take, from where the head is now: the server
        // reads the next picture after it (sendLook works it out again on io)
        int[] at = headPosition(now);
        int ms = HeadLook.walkMs(nav, at == null ? HeadLook.UNKNOWN_MS
                : HeadLook.durationMs(true, at[0], at[1], toPan, toTilt));
        sendLook(toPan, toTilt);
        ui.removeCallbacksAndMessages(LOOK_TIMER);
        ui.postAtTime(this::centreIfIdle, LOOK_TIMER, SystemClock.uptimeMillis() + HeadLook.IDLE_CENTRE_MS);
        return lookAck(true, null, ms);
    }

    /** A vendor group, a rest, or a gesture whose frames move ch7/ch8 owns the
     *  head. A speech gesture's arm frames (and its "holding") do not. */
    private boolean headBusy() {
        if (groupRunning || "rest_return".equals(phase) || "lowering".equals(phase)) return true;
        String id = active;
        if (!"running".equals(phase) || id == null) return false;
        if (BodyGestures.isHead(id) || "pageant".equals(id)) return true;    // the pageant turns ch7
        List<BodyGestures.Frame> frames = framesFor(id);
        // greet_arm, rest: groups; the handshake (group 6, or our own frames since 25 Nov -- it
        // keeps the head still while the hand is out, as group 6 did): none come from framesFor
        if (frames == null) return true;
        for (BodyGestures.Frame frame : frames) {
            if (frame.targets.containsKey(HeadLook.PAN) || frame.targets.containsKey(HeadLook.TILT)) return true;
        }
        return false;
    }

    private int[] headPosition(long now) {
        synchronized (lookLock) {
            if (!moveValid) return null;
            return HeadLook.position(moveFromKnown, moveFromPan, moveFromTilt, moveToPan, moveToTilt,
                    moveStart, moveMs, now);
        }
    }

    /** Something moved or stopped the head without saying where it left it. */
    private void headLost() {
        synchronized (lookLock) {
            moveValid = false;
        }
    }

    /** On io, like every arm command: the gates again under the arm's lock
     *  (a stop between the prompt and here wins), then one timed line. The
     *  move's time comes from where the head is -- the slow UNKNOWN_MS when
     *  nobody knows (after a group, a stop, at start). */
    private void sendLook(int toPan, int toTilt) {
        final int gen = generation.get();
        final int mine = lookSeq.incrementAndGet();
        io.execute(() -> {
            try {
                if (mine != lookSeq.get()) return;
                host.ensureArm();
                synchronized (armGate) {
                    if (mine != lookSeq.get() || gen != generation.get() || latched()
                            || (host.navBlock() != null && !HeadLook.walkSafe(host.navBlock(), toPan, toTilt))
                            || headBusy()) return;
                    long now = SystemClock.elapsedRealtime();
                    int[] at = headPosition(now);
                    int ms = HeadLook.walkMs(host.navBlock(), at == null ? HeadLook.UNKNOWN_MS
                            : HeadLook.durationMs(true, at[0], at[1], toPan, toTilt));
                    String line = HeadLook.command(toPan, toTilt, ms);
                    if (line == null) return;
                    // From here the head is where THIS move takes it (headPosition), no longer at the
                    // centre a head gesture left it: a head gesture's prefix reads which (8 Dec --
                    // headKnown used to stay true through every look after a head gesture).
                    headKnown = false;
                    arm.writeLine(line);
                    synchronized (lookLock) {
                        moveFromKnown = at != null;
                        if (at != null) {
                            moveFromPan = at[0];
                            moveFromTilt = at[1];
                        }
                        moveToPan = toPan;
                        moveToTilt = toTilt;
                        moveStart = now;
                        moveMs = ms;
                        moveValid = true;
                    }
                }
            } catch (Exception e) {
                Log.w(TAG, "head look failed", e);
                headLost();
            }
        });
    }

    /** No look for IDLE_CENTRE_MS: the head comes back to centre by itself (a
     *  call that ended, a server that died). Waits out a gesture that owns the
     *  head; a stop latch skips it. A walk does not (a centre look passes it). */
    private void centreIfIdle() {
        long now = SystemClock.elapsedRealtime();
        String reason = HeadLook.refusal(enabled(), host.operatorVisible(), host.foreground(), host.navBlock(),
                latched(now), headBusy(), false, true);
        synchronized (lookLock) {
            if (now - lastLookAt < HeadLook.IDLE_CENTRE_MS) return;
            if (reason == null) lastLookAt = now;
        }
        int[] at = headPosition(now);
        if (reason == null && at != null && at[0] == HeadLook.CENTRE && at[1] == HeadLook.CENTRE) return;
        if ("busy".equals(reason)) {
            ui.postAtTime(this::centreIfIdle, LOOK_TIMER, SystemClock.uptimeMillis() + 3000L);
            return;
        }
        if (reason == null) sendLook(HeadLook.CENTRE, HeadLook.CENTRE);
    }

    private static String lookAck(boolean accepted, String reason, int ms) {
        try {
            return new JSONObject()
                    .put("accepted", accepted)
                    .put("action", "look")
                    .put("reason", reason == null ? JSONObject.NULL : reason)
                    .put("ms", ms < 0 ? JSONObject.NULL : Integer.valueOf(ms))
                    .toString();
        } catch (Exception e) {
            return "{\"accepted\":false,\"reason\":\"bad_request\"}";
        }
    }

    /** A recorded arm pose goes up quicker (owner 28 Nov: "เร็วขึ้น", BodyGestures.quicker -- its
     *  frames but the last at ARM_PLAY_PCT) and comes back down slowly (owner 6 Nov: "ให้ขยับลงช้าๆ"):
     *  every reader -- the gates, the estimate, the watchdog, the play -- sees the same frames. */
    private List<BodyGestures.Frame> framesFor(String id) {
        BodyPoseStore.Pose pose = poses.get(id);
        // A pose saved while an id was needs_mapping/direction_known is not what plays once it is
        // verified (review 8 Dec: head_left/right recorded under the old "ch7 + is image-right"
        // belief would turn the wrong way forever -- checkSave refuses to overwrite a verified id).
        if (pose != null && !BodyGestures.VERIFIED.equals(BodyGestures.builtInStatus(id))) {
            return BodyGestures.lowerLastSlowly(BodyGestures.quicker(pose.frames));
        }
        return BodyGestures.builtInFrames(id);
    }

    private boolean rateLimited(long now) {
        while (!starts.isEmpty() && now - starts.peekFirst() >= 60000L) starts.pollFirst();
        return starts.size() >= BodyGestures.MAX_PER_MINUTE;
    }

    private boolean speechRateLimited(long now) {
        while (!speechStarts.isEmpty() && now - speechStarts.peekFirst() >= 60000L) speechStarts.pollFirst();
        return speechStarts.size() >= BodyGestures.MAX_SPEECH_PER_MINUTE;
    }

    /** busy is already held. Returns the estimate in ms, or -1 for none. */
    private int begin(String id, long now, boolean speech) {
        return begin(id, now, speech, false);
    }

    /** `armOut`: a speech beat left the arm out (request) -- these frames end in the rest. */
    private int begin(String id, long now, boolean speech, boolean armOut) {
        attempts.incrementAndGet();
        (speech ? speechStarts : starts).addLast(now);
        phase = "running";
        active = id;
        record(id, "started", null);
        final int gen = generation.get();
        final List<BodyGestures.Frame> frames = framesFor(id);
        int est = -1;
        if ("handshake".equals(id)) est = BodyGestures.HANDSHAKE_EST_MS;
        else if (frames != null) {
            BodyGestures.Frame prefix = BodyGestures.isHead(id) ? headPrefixNow() : null;
            est = BodyGestures.totalMs(frames) + (prefix == null ? 0 : prefix.durationMs);
        }
        host.changed();
        io.execute(() -> play(id, gen, frames, speech, armOut));
        return est;
    }

    /** A head gesture's way to centre before its own frames (BodyGestures.headPrefixFrom): from
     *  the last look's known move, nothing when a head gesture left it at centre and no look came
     *  since (headKnown), the blind slow one otherwise. */
    private BodyGestures.Frame headPrefixNow() {
        return BodyGestures.headPrefixFrom(headPosition(SystemClock.elapsedRealtime()), headKnown);
    }

    /** On io. Everything queued before a stop re-checks before it moves. */
    private void play(String id, int gen, List<BodyGestures.Frame> frames, boolean speech, boolean armOut) {
        if (stale(gen)) return;
        try {
            host.ensureArm();
        } catch (Exception e) {
            Log.e(TAG, "arm connect failed for " + id, e);
            finish(gen, "failed", "arm_unavailable");
            return;
        }
        try {
            if ("handshake".equals(id) && BodyGestures.HANDSHAKE_OWN_FRAMES) {
                playOwnHandshake(gen);       // our frames, not group 6 (owner 25 Nov)
                return;
            }
            if ("handshake".equals(id) || "greet_arm".equals(id)) {
                synchronized (armGate) {
                    if (stale(gen)) return;
                    groupRunning = true;
                    groupAgfSeen = false;
                    groupHoldMs = "handshake".equals(id) ? BodyGestures.HANDSHAKE_HOLD_MS : BodyGestures.GREET_HOLD_MS;
                    headKnown = false;
                    headLost();          // the group moves the head too
                    arm.playGroup("handshake".equals(id) ? BodyGestures.HANDSHAKE_GROUP : BodyGestures.GREET_GROUP);
                }
                stopIfOvertaken(gen);
                // a lost #AGF must not leave the arm out
                later(gen, () -> restReturn(gen, "no #AGF heard"), BodyGestures.GROUP_FALLBACK_MS);
                Log.i(TAG, "gesture " + id + ": group requested via SDK");
                return;
            }
            if ("rest".equals(id)) {
                synchronized (armGate) {
                    if (stale(gen)) return;
                    // phase moves only while the gen is still current: a stop
                    // that set it idle cannot be overwritten to rest_return
                    // (which kept moving() true and the SafetyBar up)
                    phase = "rest_return";
                    headKnown = false;
                    headLost();
                    arm.resetHome();
                }
                stopIfOvertaken(gen);
                later(gen, () -> finish(gen, "done", null), BodyGestures.REST_AGF_TIMEOUT_MS);
                host.changed();
                return;
            }
            if (stale(gen)) return;
            if (frames == null) {
                finish(gen, "failed", "needs_mapping");
                return;
            }
            String bad = BodyGestures.checkFrames(frames, voiceChannels());
            if (bad != null) {
                Log.w(TAG, "gesture " + id + " refused at play time: " + bad);
                finish(gen, "failed", "needs_mapping");
                return;
            }
            final boolean head = BodyGestures.isHead(id);
            final boolean restAfter = armOut || BodyGestures.restAfter(frames);
            // Any frames on ch7/ch8 move the head -- a recorded speech pose can (review 8 Dec): the
            // head is unknown from here until they end, back at centre (withHeadReturn).
            final boolean movesHead = head || BodyGestures.touchesHead(frames);
            ArrayList<BodyGestures.Frame> sequence = new ArrayList<>();
            // (looks wait: headBusy() is true from begin() on, and io runs them in order)
            BodyGestures.Frame prefix = head ? headPrefixNow() : null;
            if (prefix != null) sequence.add(prefix);
            sequence.addAll(BodyGestures.withHeadReturn(frames));
            ArrayList<ArmController.PoseFrame> poseFrames = new ArrayList<>();
            for (BodyGestures.Frame frame : sequence) {
                poseFrames.add(new ArmController.PoseFrame(frame.targets, frame.durationMs));
            }
            // Review #13: a frame run that ends without onDone (the board
            // dropped off mid-run) used to leave busy, the SafetyBar and every
            // gate stuck. onAbort ends it at the source; this watchdog is the
            // backstop, and does nothing once the gesture left "running"
            // (done, or already returning to rest after the frames).
            final int attempt = attempts.get();
            later(gen, () -> {
                if (attempt == attempts.get() && "running".equals(phase)) finish(gen, "failed", "arm_unavailable");
            }, BodyGestures.totalMs(sequence) + BodyGestures.REST_AFTER_FRAMES_MS + FRAMES_WATCHDOG_SLACK_MS);
            synchronized (armGate) {
                if (stale(gen)) return;
                // Review2 #23: the head is "unknown" from the moment a head
                // sequence starts until ITS onDone. A stop, halt, abort or the
                // watchdog mid head-move left ch7/ch8 wherever they were, its
                // centre frame never ran, and the next head gesture skipped
                // the slow HEAD_PREFIX_MS from an unknown pose (ch8 stalled and
                // burned on 12 Sep).
                if (movesHead) headKnown = false;
                if (movesHead) headLost();     // a look's position is gone with it
                arm.playFrames(poseFrames, () -> gen == generation.get() && !latched(), () -> {
                    if (gen != generation.get()) return;
                    // centred: a head gesture's prefix put ch7 AND ch8 at centre and its frames end
                    // there; a pose's return brings back only the channels it touched (second review)
                    if (head) headKnown = true;
                    if (speech) hold(gen, id);
                    else if (restAfter) later(gen, () -> restReturn(gen, "after frames"), BodyGestures.REST_AFTER_FRAMES_MS);
                    else finish(gen, "done", null);
                }, () -> {
                    Log.w(TAG, "gesture " + id + ": arm board lost mid-run");
                    finish(gen, "failed", "arm_unavailable");
                });
            }
            stopIfOvertaken(gen);
        } catch (Exception e) {
            Log.e(TAG, "gesture " + id + " failed", e);
            finish(gen, "failed", "arm_unavailable");
        }
    }

    /** On io, after the arm connect: our own handshake (BodyGestures.HANDSHAKE_OWN_FRAMES, owner
     *  25 Nov -- group 6 bent the elbow back UP on its way down). The hand goes out in one frame
     *  (handshakeOffer), stays out HANDSHAKE_HOLD_MS for the guest, then comes down slowly in
     *  lowerThenRest -- the same slow frame and group 99 the group-6 handshake ends with, now
     *  actually lowering from the offer. The server sees what it always saw: "started" (begin),
     *  then "done" after group 99, est HANDSHAKE_EST_MS; busy is held throughout and the head is
     *  left alone (headBusy) as during group 6.
     *  Nothing here waits on #AGF: groupRunning stays false, so an #AGF the board may send for a
     *  frame is never read as group 6's; the frame run's own end starts the hold. */
    private void playOwnHandshake(int gen) {
        String bad = BodyGestures.handshakeProblem();
        if (bad != null) {
            Log.w(TAG, "own handshake refused at play time: " + bad);
            finish(gen, "failed", "needs_mapping");
            return;
        }
        final BodyGestures.Frame offer = BodyGestures.handshakeOffer();
        final ArrayList<ArmController.PoseFrame> frames = new ArrayList<>();
        frames.add(new ArmController.PoseFrame(offer.targets, offer.durationMs));
        // the backstop (review #13's rule for any frame run): an offer that never reports -- no
        // onDone, no onAbort -- still comes down, slowly; past the hold, never inside it
        final int attempt = attempts.get();
        later(gen, () -> {
            if (attempt == attempts.get() && "running".equals(phase) && "handshake".equals(active)) {
                lowerThenRest(gen, "offer overran");
            }
        }, offer.durationMs + BodyGestures.HANDSHAKE_HOLD_MS + FRAMES_WATCHDOG_SLACK_MS);
        try {
            synchronized (armGate) {
                if (stale(gen)) return;
                groupRunning = false;        // no group: an #AGF in the offer or the hold is not ours
                arm.playFrames(frames, () -> gen == generation.get() && !latched(),
                        () -> later(gen, () -> lowerThenRest(gen, "held"), BodyGestures.HANDSHAKE_HOLD_MS), () -> {
                            Log.w(TAG, "own handshake: arm board lost mid-offer");
                            finish(gen, "failed", "arm_unavailable");
                        });
            }
            stopIfOvertaken(gen);
            Log.i(TAG, "gesture handshake: own offer " + offer.targets + " in " + offer.durationMs
                    + " ms, hold " + BodyGestures.HANDSHAKE_HOLD_MS + " ms");
        } catch (Exception e) {
            Log.e(TAG, "own handshake failed", e);
            finish(gen, "failed", "arm_unavailable");
        }
    }

    /** A speech gesture's frames are done: "done" for the server, the arm
     *  stays out, busy is free for her next beat, and group 99 follows unless
     *  one comes inside SPEECH_REST_AFTER_MS. */
    private synchronized void hold(int gen, String id) {
        if (gen != generation.get() || !"running".equals(phase)) return;
        phase = "holding";
        record(id, "done", null);
        // active stays: the arm is still out for this id, and a stop while
        // holding is reported as that gesture stopped (not an action-less row)
        busy.set(false);
        host.changed();
        later(gen, () -> speechRest(gen), BodyGestures.SPEECH_REST_AFTER_MS);
    }

    /** No beat followed: the one rest of the whole reply. Takes the arm lock
     *  like any gesture; a walk's rest or a voice gesture that started in the
     *  meantime owns the arm instead (phase is no longer holding). */
    private void speechRest(int gen) {
        synchronized (this) {
            if (gen != generation.get() || !"holding".equals(phase)) return;
            if (!busy.compareAndSet(false, true)) return;
            phase = "running";
            active = "rest";
        }
        restReturn(gen, "after speech");
    }

    /** Stale = overtaken by a stop (generation), latched, or the robot is
     *  walking. The last one ends the gesture here; the first two were ended
     *  by the stop itself. */
    private boolean stale(int gen) {
        if (gen != generation.get() || latched()) return true;
        String nav = host.navBlock();
        if (nav != null) {
            finish(gen, "failed", "nav_unknown".equals(nav) ? "nav_unknown" : "navigating");
            return true;
        }
        return false;
    }

    /** Review #3, after every arm command: a stop that arrived after the gate
     *  was released already sends its own #STOP; this one covers the SDK's
     *  unordered per-write threads from this side too. */
    private void stopIfOvertaken(int gen) {
        if (gen != generation.get() || latched()) stopArm();
    }

    /** #AGF from the board (the SDK's receive thread). The only measured
     *  end-of-gesture signal this side has (11x #CC then #AGF inside 13 s for
     *  group 6, read on 2026-09-30). */
    void onArmFinished() {
        CountDownLatch waiting = restAgf;
        if (waiting != null) waiting.countDown();
        final int gen = generation.get();
        if (groupRunning && !groupAgfSeen && "running".equals(phase)) {
            groupAgfSeen = true;
            // the vendor's handshake alone (owner 25 Nov, BodyGestures.HANDSHAKE_VENDOR_ONLY): group 6
            // has already brought the hand down -- its rest group 99 at once, no hold, no frame of ours.
            // Otherwise: wait a beat for the person to actually shake the offered hand; the handshake
            // then comes down slowly (owner 6 Nov), group 3's raised arm rests as before
            if ("handshake".equals(active) && BodyGestures.HANDSHAKE_VENDOR_ONLY) later(gen, () -> restReturn(gen, "#AGF, vendor handshake"), 0);
            else if ("handshake".equals(active)) later(gen, () -> lowerThenRest(gen, "#AGF"), groupHoldMs);
            else later(gen, () -> restReturn(gen, "#AGF"), groupHoldMs);
        } else if ("rest_return".equals(phase) && restAgf == null) {
            finish(gen, "done", null);
        }
    }

    /** The handshake's end, after its hold (owner 6 Nov: "แขนจะกลับท่าพักเอง
     *  หลังจับมือ 5 วิ ให้เอาลงช้าๆแทน" -- a guest still holding the hand said
     *  "ดึงมือแรง เจ็บ"). Group 99 alone snapped the arm back at the vendor's
     *  speed; now one slow frame of ours (BodyGestures.handshakeLowering) brings
     *  it most of the way first and group 99 finishes from there. The board
     *  moves each channel from where it is -- group 6's end pose -- to the
     *  frame's targets over its time. Busy stays held (no gesture, look or
     *  walk-rest starts in the middle), a stop voids it like any frame run,
     *  and a lowering that never reports still gets its group 99. */
    private void lowerThenRest(int gen, String why) {
        final BodyGestures.Frame down = BodyGestures.handshakeLowering();
        synchronized (this) {
            if (gen != generation.get() || !"running".equals(phase)) return;
            if (host.operatorVisible()) {          // the operator owns the arm now
                finish(gen, "stopped", "operator_screen");
                return;
            }
            groupRunning = false;
            phase = "lowering";
        }
        host.changed();
        later(gen, () -> restReturn(gen, why + ", lowering overran", "lowering"),
                down.durationMs + FRAMES_WATCHDOG_SLACK_MS);
        final ArrayList<ArmController.PoseFrame> frames = new ArrayList<>();
        frames.add(new ArmController.PoseFrame(down.targets, down.durationMs));
        io.execute(() -> {
            try {
                synchronized (armGate) {     // review #3: no stop between the check and the command
                    if (gen != generation.get() || latched()) return;
                    if (!"lowering".equals(phase)) return;     // its backstop already rested it
                    // a beat after the frame, as after any frames (REST_AFTER_FRAMES_MS): an #AGF the
                    // board may send for the frame must not be read as group 99's (review 6 Nov)
                    arm.playFrames(frames, () -> gen == generation.get() && !latched(),
                            () -> later(gen, () -> restReturn(gen, why + ", lowered", "lowering"),
                                    BodyGestures.REST_AFTER_FRAMES_MS), () -> {
                                Log.w(TAG, "handshake lowering: arm board lost mid-run");
                                finish(gen, "failed", "arm_unavailable");
                            });
                }
                stopIfOvertaken(gen);
                Log.i(TAG, "handshake lowering slowly (" + why + ")");
            } catch (Exception e) {
                // the arm is still out: the vendor's rest beats leaving it there
                Log.e(TAG, "handshake lowering failed", e);
                restReturn(gen, why + ", lowering failed", "lowering");
            }
        });
    }

    /** Group 6 ends at its final pose and a PWM board cannot be asked to undo
     *  that; the SECOND greeting replayed group 6 from its own end pose and
     *  "มือไม่ขึ้น" (2026-09-30). So every arm gesture ends in the vendor's
     *  own rest group 99. */
    private void restReturn(int gen, String why) {
        restReturn(gen, why, "running");
    }

    /** `from` is the one phase this return may end: "running" for every
     *  gesture, "lowering" only from the handshake's own lowering (its onDone,
     *  its backstop or its failure -- whichever comes first wins, the check
     *  and the set under one lock). A "running" return finds a lowering and
     *  does nothing: the 30 s no-#AGF fallback must not cut a slow lowering
     *  short with group 99 (review 6 Nov). */
    private void restReturn(int gen, String why, String from) {
        synchronized (this) {
            if (gen != generation.get() || !from.equals(phase)) return;
            if (host.operatorVisible()) {          // the operator owns the arm now
                finish(gen, "stopped", "operator_screen");
                return;
            }
            groupRunning = false;
            phase = "rest_return";
        }
        host.changed();
        io.execute(() -> {
            try {
                synchronized (armGate) {     // review #3: no stop between the check and the command
                    if (gen != generation.get() || latched()) return;
                    // resetHome, not playGroup: playGroup's range is the operator's
                    // 1-26 and refuses 99 (seen live 2026-09-30)
                    arm.resetHome();
                    headKnown = false;
                    headLost();
                }
                stopIfOvertaken(gen);
                Log.i(TAG, "arm returned to rest group 99 (" + why + ")");
            } catch (Exception e) {
                Log.e(TAG, "rest return failed", e);
                finish(gen, "failed", "arm_unavailable");
                return;
            }
            later(gen, () -> finish(gen, "done", null), BodyGestures.REST_AGF_TIMEOUT_MS);
        });
    }

    private void later(int gen, Runnable work, long delayMs) {
        ui.postAtTime(() -> {
            if (gen == generation.get()) work.run();
        }, TIMERS, SystemClock.uptimeMillis() + delayMs);
    }

    private synchronized void finish(int gen, String state, String reason) {
        if (gen != generation.get() || "idle".equals(phase)) return;
        // every timer belongs to the one gesture the arm lock allows; once it
        // ends, a leftover (the 30 s group fallback, the frames watchdog) must
        // not fire into the NEXT gesture, which shares this generation
        ui.removeCallbacksAndMessages(TIMERS);
        groupRunning = false;
        phase = "idle";
        lastEnd = SystemClock.elapsedRealtime();     // the cooldown runs from the END, after the rest-return
        record(active, state, reason);
        active = null;
        busy.set(false);
        host.changed();
    }

    private void record(String action, String state, String reason) {
        try {
            last = new JSONObject()
                    .put("action", action == null ? JSONObject.NULL : action)
                    .put("state", state)
                    .put("reason", reason == null ? JSONObject.NULL : reason);
        } catch (Exception ignored) {
            last = null;
        }
        seq++;
    }

    // ---- the rest before a walk (§4 "arms out before doors") -------------------

    /** On io: play group 99 and wait for its #AGF. True only on a real #AGF
     *  inside the timeout -- no #AGF or no arm board means the walk does not
     *  start (arms_not_rest), because doors need the arms in. */
    boolean restBeforeRun(long timeoutMs) {
        final int gen;
        final CountDownLatch agf = new CountDownLatch(1);
        synchronized (this) {
            if (latched() || !busy.compareAndSet(false, true)) return false;
            gen = generation.get();
            attempts.incrementAndGet();
            phase = "running";
            active = "rest";
            record("rest", "started", null);
            restAgf = agf;
        }
        host.changed();
        boolean rested = false;
        try {
            host.ensureArm();
            synchronized (armGate) {         // review #3
                if (gen != generation.get() || latched()) return false;
                arm.resetHome();
                headKnown = false;
                headLost();
            }
            rested = agf.await(timeoutMs, TimeUnit.MILLISECONDS) && gen == generation.get();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } catch (Exception e) {
            Log.e(TAG, "rest before run failed", e);
        } finally {
            restAgf = null;
            finish(gen, rested ? "done" : "failed", rested ? null : "arm_unavailable");
        }
        return rested;
    }

    // ---- stops -------------------------------------------------------------------

    /** Explicit stop, or loss of control (onPause, focus, operator screen,
     *  onDestroy). The latch and the voided timers happen HERE, on the
     *  calling thread; only the SDK call goes to body-stopper. */
    void stop(String reason) {
        latchedUntil = SystemClock.elapsedRealtime() + BodyGestures.STOP_LATCH_MS;
        latchSets.incrementAndGet();      // MainActivity's sibling takeover: "no other stop since"
        voidEverything(reason);
        stopArm();
        // Review2 #21: the page hears it AFTER the arm stop is queued. The
        // notification reaches the WebView (evaluateJavascript) on the calling
        // thread; on the renderer-death path that view may be dead, and a
        // throw there used to skip stopArm() entirely.
        host.changed();
    }

    /** The chassis stop paths that are not a body stop (return to the face,
     *  a controller unplugged): the arm stops and nothing pending may move
     *  it later, but no latch. */
    void halt() {
        voidEverything(null);
        stopArm();
        host.changed();     // review2 #21: after the stop, as in stop()
    }

    /** Review2 #10: the arm's serial link died (ArmController.linkLost). A
     *  gesture in flight -- a group waiting for #AGF, a rest-return, a walk's
     *  rest -- ends as failed/arm_unavailable, which is what happened, then
     *  the halt voids its timers and wakes a walk's rest wait under a new
     *  generation, so the walk is refused now (arms_not_rest), not after
     *  15 s -- and never counted as rested. A frame gesture was already ended
     *  by its own onAbort; finish() is a no-op on it. No latch: nobody
     *  pressed STOP. */
    void armLost() {
        finish(generation.get(), "failed", "arm_unavailable");
        halt();
    }

    private void stopArm() {
        final int stoppedAt = generation.get();
        try {
            bodyStopper.execute(() -> {
                arm.stopAll();
                // review #3: the SDK's write threads are unordered, so a group
                // sent just before the stop can land after the first #STOP.
                // The repeat is skipped once anything newer owns the arm.
                SystemClock.sleep(STOP_REPEAT_MS);
                if (generation.get() == stoppedAt && !busy.get()) arm.stopAll();
            });
        } catch (RuntimeException closing) {
            arm.stopAll();     // after shutdown (app closing): stop here rather than not at all
        }
    }

    /** The operator played a group: it owns the next #AGF, so a scheduled
     *  rest-return of an earlier gesture is void. */
    void voidRestReturn() {
        voidEverything("operator_screen");
        host.changed();
    }

    /** The caller notifies (host.changed) -- after its arm stop, review2 #21. */
    private void voidEverything(String reason) {
        synchronized (armGate) {     // review #3: never between a gate check and its arm command
            generation.incrementAndGet();
            lookSeq.incrementAndGet();      // a queued head look is void too
        }
        headLost();                         // a stop can leave the head mid-move
        ui.removeCallbacksAndMessages(TIMERS);
        CountDownLatch waiting = restAgf;
        if (waiting != null) waiting.countDown();    // a rest-before-run wakes, sees the new generation, refuses
        synchronized (this) {
            groupRunning = false;
            if (!"idle".equals(phase)) {
                record(active, "stopped", reason);
                lastEnd = SystemClock.elapsedRealtime();
            }
            phase = "idle";
            active = null;
            busy.set(false);
        }
    }

    // ---- poses ---------------------------------------------------------------------

    /** "บันทึกร่างนี้เป็นท่า…". Returns null when saved, else the Thai rule. */
    String savePose(String id, List<ArmController.PoseFrame> draft, boolean playedOk) {
        ArrayList<BodyGestures.Frame> frames = new ArrayList<>();
        for (ArmController.PoseFrame frame : draft) frames.add(new BodyGestures.Frame(frame.durationMs, frame.targets));
        String refusal = poses.save(id, frames, "", playedOk, voiceChannels());
        if (refusal == null) host.changed();
        return refusal;
    }

    void shutdown() {
        bodyStopper.shutdown();
    }

    private static String ack(boolean accepted, String id, String reason, String status, int estMs) {
        try {
            return new JSONObject()
                    .put("accepted", accepted)
                    .put("action", id == null ? JSONObject.NULL : id)
                    .put("reason", reason == null ? JSONObject.NULL : reason)
                    .put("status", status == null ? JSONObject.NULL : status)
                    .put("est_ms", estMs < 0 ? JSONObject.NULL : estMs)
                    .toString();
        } catch (Exception e) {
            return "{\"accepted\":false,\"reason\":\"bad_request\"}";
        }
    }
}

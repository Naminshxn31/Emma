package com.emma.robot.control;

import android.app.Activity;
import android.app.BroadcastOptions;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.hardware.input.InputManager;
import android.media.AudioManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.Gravity;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.graphics.Typeface;
import android.text.InputType;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import com.slamtec.slamware.SlamwareCorePlatform;
import com.slamtec.slamware.action.ActionStatus;
import com.slamtec.slamware.action.IMoveAction;
import com.slamtec.slamware.action.MoveDirection;
import com.slamtec.slamware.robot.Pose;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Standalone Xbox controller for the robot's SLAMTEC chassis.
 *
 * The controller is paired to Android on the robot. Commands go from this
 * Android board to the chassis over its internal Ethernet link; no PC, web
 * page, ADB tunnel, Emma server, token, or vendor application is in the path.
 * Nothing moves merely because the app or controller connects: the operator
 * must arm this screen once with A, then move the left stick. Returning the
 * stick to centre is the driving deadman; B and every loss-of-control path
 * still stop and disarm the chassis.
 *
 * It is also the native end of Emma's body and navigation
 * (docs/emma-body-nav-design-2026-10-08.md): it implements the face's
 * {@link EmmaFace.Bridge}, owns the {@link BodyController} (one lock on the
 * arm) and the {@link NavLauncher} (one leg of a walk through su), and the
 * native red SafetyBar -- the only STOP on screen, so it still works when the
 * page, the WebView or the server is dead. Every stop path stops BOTH.
 */
public final class MainActivity extends Activity
        implements InputManager.InputDeviceListener, EmmaFace.Bridge {
    private static final String TAG = "EmmaRobotAndroid";
    private static final String BASE_URL = "http://192.168.11.1:1448";
    private static final String ACTIONS = "/api/core/motion/v1/actions";
    private static final String CURRENT_ACTION = ACTIONS + "/:current";
    private static final String LASER_SCAN = "/api/core/system/v1/laserscan";
    private static final String POWER = "/api/core/system/v1/power/status";
    private static final String ROBOT_INFO = "/api/core/system/v1/robot/info";
    private static final String SDK_HOST = "192.168.11.1";
    private static final int SDK_PORT = 1445;
    private static final String VENDOR_PACKAGE = "com.aobo.robot.ai3";
    private static final int ARM_GROUP_MIN = 1;
    private static final int ARM_GROUP_MAX = 26;
    private static final int SERVO_CHANNEL_MIN = 1;
    private static final int SERVO_CHANNEL_MAX = 20;
    private static final int SERVO_PULSE_STEP = 40;
    private static final String STUDIO_PREFS = "emma_arm_studio";
    private static final String STUDIO_DRAFT = "draft_json";

    private static final int DIR_NONE = -1;
    private static final int DIR_FORWARD = 0;
    private static final int DIR_BACKWARD = 1;
    private static final int DIR_RIGHT = 2;
    private static final int DIR_LEFT = 3;

    private static final float STICK_DEAD_ZONE = 0.38f;
    private static final double CLEARANCE_METRES = 0.15;
    private static final double UNDOCK_STOP_MARGIN_METRES = 0.15;
    private static final double ARC_RADIANS = Math.toRadians(35.0);
    private static final float UNDOCK_METRES = 0.15f;
    private static final long UNDOCK_TIMEOUT_MS = 6000L;
    private static final int HTTP_TIMEOUT_MS = 800;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private final AtomicBoolean pumping = new AtomicBoolean(false);
    private final AtomicInteger generation = new AtomicInteger(0);
    /** Bumped by every stopAndDisarm. An operator arm command checks
     *  `upperBodyArmed` on the UI thread and then waits its turn on `io` --
     *  behind a stick drive, a base-status poll (up to ~26 s) or the ~5 s arm
     *  connect. Review 12 Oct: B pressed in that gap sent #STOP, and then the
     *  queued group ran anyway. A command runs only if no stop came after it
     *  was queued. (Not `generation`: a stick direction change bumps that.) */
    private final AtomicInteger armStops = new AtomicInteger(0);
    // The greeting's rest-return (group 99 on #AGF + hold, a fallback timer,
    // voided by any stop or operator group) moved into BodyController, which
    // now does the same for every arm gesture: one lock, one wave counter.
    private static final String FACE_TOKEN = "face_token";

    private InputManager inputManager;
    private TextView controllerText;
    private TextView baseText;
    private TextView stateText;
    private TextView axesText;
    private TextView upperBodyText;
    private TextView armGroupText;
    private TextView servoText;
    private TextView channelEvidenceText;
    private TextView poseDraftText;
    private TextView armCommandText;
    private Button armButton;
    private Button upperBodyButton;

    private volatile boolean screenArmed = false;
    /** The gamepad drives with her face up (START held + A; owner 30 Nov, the debut by hand): the operator screen's
     *  own drive -- screenArmed, the pump, its lidar stop -- with the face, her call and the arm gate where they are.
     *  Reported to the server as nav_status.hand_drive (faceDriveState). */
    private volatile boolean faceDrive = false;
    /** elapsedRealtime of the last wheel pulse while faceDrive: "moving" until FACE_DRIVE_STILL_MS after it. */
    private volatile long faceDriveLastPulse = 0L;
    /** elapsedRealtime of the last velocity command the board took (SENT / RENEWED) -- what a stop's DELETE asks about.
     *  Not faceDriveLastPulse: that is marked BEFORE the first send (so "moving" reaches the server first), and the first
     *  push's takeover runs inside that send -- a stop then must leave the other driver's action alone (review round 3). */
    private volatile long faceDriveLastSent = 0L;
    private static final long FACE_DRIVE_STILL_MS = 1200L;
    /** START pressed, then A within this (owner 30 Nov on the pad: pressed one after the other, not held). */
    private static final long START_THEN_A_MS = 1500L;
    private volatile long startPressedAt = 0L;
    /** The "hand is out" note said once per hold (the velocity loop's). */
    private volatile boolean faceDriveHoldSaid = false;
    /** The gamepad's drive with her face up is the board's velocity control (owner 30 Nov 21:10, the first drive: "เวลาโค้ง
     *  เหมือนจะต้องหยุดก่อนค่อยโค้งดูไม่สมูทเลย" -- moveBy's pulses were one direction at a time): a forward speed and a turn
     *  together, eased (FaceDriveMath), over its own SDK socket (BoardVelocity), on its own thread -- never `io`, where the
     *  arm's work and the stops run. One loop at a time; it runs while the drive is armed. */
    private final ExecutorService faceVelIo = Executors.newSingleThreadExecutor();
    private final java.util.concurrent.atomic.AtomicBoolean faceVelRunning =
            new java.util.concurrent.atomic.AtomicBoolean(false);
    /** A command every 100 ms: the board's watchdog stops the wheels ~1 s without one (app/slamware_sdk.py). */
    private static final long FACE_VEL_TICK_MS = 100L;
    /** The board answers in a few ms on its own link; no answer in this = the link is gone (the drive ends, DELETE sent). */
    private static final int FACE_VEL_TIMEOUT_MS = 600;
    /** Each START+A arming attempt's own token: a late success post of an earlier attempt arms nothing (review 2). */
    private final AtomicInteger faceDriveAttempt = new AtomicInteger(0);
    /** The pageant asked while the gamepad may drive (owner 30 Nov ~19:00: "โบกท่านางงามพร้อมพูดระหว่างขับ" -- card 1's own
     *  exception, the one arm that may be up while the wheels turn): set before its request, down once it is over. */
    private volatile boolean pageantWithDrive = false;
    /** A stop froze a gesture (its record "stopped"): the arm may be out until a later one comes to rest ("done") --
     *  kept here, so a refusal recorded "failed" since (it never moved the arm) does not read as "down" (review 3). */
    private volatile boolean armFrozen = false;
    /** The lidar off the drive's path with her face up (owner 30 Nov: "ไม่อยากให้มันสะดุ้ด ให้มันขับแบบไม่หยุดเอง"): read on
     *  its own thread every FACE_SCAN_MS; the velocity loop reads the last one -- its points in her frame (x ahead, y left)
     *  and when it was asked for, ONE object, so the age always belongs to the points (review 30 Nov: two fields could
     *  pair a new time with an old scan). Points, not one figure: the strip they are read in bends with the curve she is
     *  on at that tick (FaceDriveMath.frontFree's kappa, review round 2). */
    private final ExecutorService faceScanIo = Executors.newSingleThreadExecutor();
    private volatile FaceScan faceFront = null;

    private static final class FaceScan {
        final double[] xs, ys;
        final int n;
        final long at;

        FaceScan(double[] xs, double[] ys, int n, long at) {
            this.xs = xs;
            this.ys = ys;
            this.n = n;
            this.at = at;
        }
    }
    private volatile boolean faceScanRunning = false;
    private static final long FACE_SCAN_MS = 150L;
    /** A scan older than this is not one: nothing forward (never the drive ending) until a fresh one. 600 = the 150 ms
     *  period + a slow 117 KB REST read, twice over (review 30 Nov: 350 braked hard on one slow read mid-drive). */
    private static final long FACE_SCAN_STALE_MS = 600L;
    private volatile boolean controllerConnected = false;
    private volatile boolean baseConnected = false;
    private volatile boolean baseDocked = false;
    private volatile int direction = DIR_NONE;
    private volatile float lastX = 0f;
    private volatile float lastY = 0f;
    private volatile SlamwareCorePlatform sdkPlatform;
    private volatile IMoveAction sdkMove;
    private volatile boolean upperBodyArmed = false;
    /** The arm board's serial link was up (onArmConnected) -- so a disconnect
     *  is a real loss, not the SDK tidying up before its first connect. */
    private volatile boolean armLinkUp = false;
    private volatile boolean faceForeground = false;
    private volatile int selectedArmGroup = 3;
    private volatile int selectedServoChannel = 5;
    private volatile int selectedServoPulse = 1500;
    private MotionDraft motionDraft;
    private ArmController upperBody;
    private EmmaFace emmaFace;
    private BodyController body;
    private NavLauncher nav;
    /** The walk back to the dock after idle (owner 10 Oct, default off). */
    private AutoReturn autoReturn;
    /** The Emma server on the robot itself (scripts/robot_server.py): started
     *  and watched from here, never stopped -- it serves the face. */
    private ServerLauncher server;
    private TextView serverText;
    /** The mic array's direction features (docs/listening-focus-2026-10-09.md):
     *  runs only while the face is in front and the server asks for it. */
    private ArrayListener array;
    private TextView arrayText;
    private Button arrayButton;
    private volatile boolean windowFocused = false;
    // ---- sibling takeover (24 Nov 2026, NavRules.siblingTakeover) -- main thread only ----
    /** Sent at onStart by whichever of the three Emma apps comes in front, to the other two. */
    static final String SIBLING_IN_FRONT = "com.emma.robot.SIBLING_IN_FRONT";
    /** elapsedRealtime of the first foreground loss (pause / focus) of a run of them; 0 = none pending. */
    private long foregroundLostAt = 0L;
    private long bodyLatchBeforeLoss = 0L;
    private long navLatchBeforeLoss = 0L;
    private int bodyLatchSetsAtLoss = 0;
    private int navLatchSetsAtLoss = 0;
    private boolean otherStopSinceLoss = false;
    private boolean stoppedSinceLoss = false;
    /** The app's own media volume is due (`applyAppVolume`): at its start and whenever it comes back from behind another
     *  screen (onStop) -- not on a dialog's pause, so a level staff set by hand stays while the app stays in front. */
    private boolean appVolumeDue = true;
    private BroadcastReceiver siblingReceiver;
    private Button bodyEnabledButton;
    private Button directionKnownButton;
    private Button navEnabledButton;
    private Button armRestButton;
    private Button autoReturnButton;
    private TextView autoIdleText;
    private Button voiceChannelButton;
    private TextView voiceChannelsText;
    private TextView poseTargetText;
    private TextView bodyNavText;
    private TextView navCheckText;
    private EditText faceTokenInput;
    private int poseTargetIndex = 0;
    /** The next captured keyframe's length, from BodyGestures.STUDIO_FRAME_MS
     *  (last = 3000 ms, what every frame used to be). */
    private int frameMsIndex = BodyGestures.STUDIO_FRAME_MS.length - 1;
    private TextView frameMsText;
    private static final long CORNER_HOLD_MS = 3000;   // deliberate 3s hold, not a stray long-press
    private boolean cornerHeld;
    private final Runnable cornerRevealRun = () -> {
        if (cornerHeld) { cornerHeld = false; toggleOperator(); }
    };
    private View operatorRoot;
    private volatile boolean operatorVisible = false;
    private boolean startHeld = false;
    /** The staff code in front of the whole app (owner 7 Dec 2026, AppLock): while it is up the Emma page is not
     *  loaded (cold start) or not resumed (back in front), the corner hold, the pad's START+SELECT and the stick do
     *  nothing -- only B still stops. */
    private AppLock appLock;
    private View lockRoot;
    private TextView lockDots;
    private TextView lockMessage;
    private final StringBuilder lockTyped = new StringBuilder();
    /** emmaFace.start has run: the page was loaded once (the lock at a cold start holds it back). */
    private boolean faceStarted = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        inputManager = (InputManager) getSystemService(INPUT_SERVICE);
        SharedPreferences studio = getSharedPreferences(STUDIO_PREFS, MODE_PRIVATE);
        motionDraft = MotionDraft.fromJson(studio.getString(STUDIO_DRAFT, ""));
        upperBody = new ArmController(this, new ArmController.Listener() {
            @Override public void onArmConnected(String port) {
                // Review2 #24: no `upperBodyArmed = true` here. The SDK posts
                // this to the main looper AFTER its connect thread set the
                // flag ArmController.connect polls, so for a voice gesture it
                // could land after ensureArm's reset and leave the operator's
                // Y/servo/draft keys working without X. Arming happens only in
                // connectUpperBody (the X press).
                armLinkUp = true;
                updateUpperBody("แขน: เชื่อมแล้ว " + port, 0xFF5EE6A8);
            }
            @Override public void onArmDisconnected() {
                upperBodyArmed = false;
                // Review #13: a frame gesture whose board dropped off never
                // finished -- busy, the SafetyBar and every gate stuck until
                // somebody pressed STOP (which then latched body AND nav for
                // 60 s). halt() ends it with no latch.
                boolean wasUp = armLinkUp;
                armLinkUp = false;
                if (wasUp && body != null) body.halt();
                updateUpperBody("แขน: ยังไม่เชื่อม", 0xFFFFC857);
            }
            @Override public void onArmError(String detail) {
                upperBodyArmed = false;
                updateUpperBody("แขน: " + detail, 0xFFFF5F73);
            }
            @Override public void onArmCommand(String command) {
                updateArmCommand("ส่ง: " + command.trim(), 0xFF80DFFF);
            }
            @Override public void onArmData(String data) {
                updateArmCommand("ตอบ: " + data, 0xFF5EE6A8);
            }
            @Override public void onArmFinished() {
                // #AGF is the board's own "the action group finished" -- the
                // only measured end-of-gesture signal this side has (11x #CC
                // then #AGF inside 13s for group 6, read on 2026-09-30).
                // ArmController frames it across serial reads (review #30):
                // a per-chunk contains() here missed a split "#A" | "GF".
                if (body != null) body.onArmFinished();
            }
            @Override public void onArmLinkLost(String why) {
                // Review2 #10: a dead CH340 never cleared the SDK's flag, so
                // this used to go unnoticed: gestures "done" with nothing
                // moving, no reconnect until an app restart. Any thread.
                upperBodyArmed = false;
                if (body != null) body.armLost();
                updateUpperBody("แขน: บอร์ดแขนหลุด (" + why + ") — กด X เพื่อเชื่อมใหม่", 0xFFFF5F73);
            }
        });
        body = new BodyController(this, upperBody, io, new BodyController.Host() {
            @Override public boolean foreground() { return faceForeground && windowFocused; }
            @Override public boolean operatorVisible() { return operatorVisible; }
            @Override public String navBlock() {
                // the gamepad driving with her face up (faceDrive, owner 30 Nov): no arm while the wheels turn
                if ("moving".equals(faceDriveState()) && !pageantWithDrive) return "navigating";
                return nav == null ? "nav_unknown" : nav.bodyBlock();
            }
            @Override public void ensureArm() throws Exception {
                if (!upperBody.isConnected()) {
                    stopConflictingVendorApp();
                    upperBody.connect();
                }
                // a voice gesture unlocks none of the operator's manual controls
                upperBodyArmed = false;
            }
            @Override public void changed() {
                if (pageantWithDrive && !pageantUp()) pageantWithDrive = false;   // its wave is over: the rule again
                String last = lastBodyState();
                if ("stopped".equals(last)) armFrozen = true;
                else if ("done".equals(last)) armFrozen = false;
                bodyOrNavChanged(true);
            }
            @Override public boolean pageantApp() { return EmmaFace.playsPageant(MainActivity.this); }
        });
        nav = new NavLauncher(this, new NavLauncher.Host() {
            @Override public boolean foreground() { return faceForeground && windowFocused; }
            @Override public boolean operatorVisible() { return operatorVisible; }
            @Override public boolean bodyLatched() { return body.latched(); }
            @Override public boolean bodyBusy() { return body.busy(); }
            @Override public void runArmWork(Runnable work) { io.execute(work); }
            @Override public boolean restArms(long timeoutMs) { return body.restBeforeRun(timeoutMs); }
            @Override public void releaseBase() throws Exception {
                stopConflictingVendorApp();
                disconnectSdk();
            }
            @Override public void deleteBoardAction() {
                try {
                    request("DELETE", CURRENT_ACTION, null);
                } catch (Exception ignored) {
                    // best effort: the controller was already interrupted/killed
                }
            }
            @Override public void changed() { bodyOrNavChanged(false); }
        });
        autoReturn = new AutoReturn(this, nav, ui, new AutoReturn.Host() {
            @Override public boolean operatorVisible() { return operatorVisible; }
            @Override public void changed() { bodyOrNavChanged(false); }
        });
        emmaFace = new EmmaFace(this, this);
        server = new ServerLauncher(this, new ServerLauncher.Host() {
            @Override public String serverUrl() { return emmaFace.serverUrl(); }
            @Override public void changed() { publishServerStatus(); }
        });
        array = new ArrayListener(this, new ArrayListener.Host() {
            @Override public String doaUrl() { return emmaFace.doaSocketUrl(); }
            @Override public String faceToken() {
                return getSharedPreferences(BodyController.PREFS, MODE_PRIVATE).getString(FACE_TOKEN, "");
            }
            @Override public void changed() { publishArrayStatus(); }
        });
        operatorRoot = buildUi();
        FrameLayout stack = new FrameLayout(this);
        stack.addView(emmaFace.view(), new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        stack.addView(operatorRoot, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        operatorRoot.setVisibility(View.GONE);   // customer sees Emma; the operator UI stays hidden
        appLock = new AppLock(getString(R.string.unlock_pin_sha256));
        if (!appLock.enabled()) Log.w(TAG, "app lock: no staff code was built in -- this APK opens with no lock");
        lockRoot = buildLockUi();
        stack.addView(lockRoot, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        lockRoot.setVisibility(appLock.locked() ? View.VISIBLE : View.GONE);
        // No SafetyBar any more (owner, 10 Oct 2026: "ปุ่มแดงๆ ตรงนี้เอาออกได้ไหม"
        // -> "เอาออกทั้งหมด", after being told the other ways to stop). A walk
        // stops on the robot's E-stop button, gamepad B, the operator screen's
        // STOP, a spoken stop (move_body/stop_moving), the app pausing or
        // losing focus, and the main switch.
        setContentView(stack);
        // An app killed with its whole cgroup (SIGKILL, no cancel) can leave a
        // controller or a board action behind: every start reaps an orphan of a
        // dead app launcher (never a PC run).
        nav.reapOnStart();
        // Reveal the operator screen without a gamepad: a DELIBERATE 3-second hold
        // in the top-left corner. A stock long-press fires at ~0.5s, so a customer
        // resting a finger in the corner would open the chassis controls; the hold
        // is tracked in dispatchTouchEvent (observes, never consumes the taps the
        // Emma page needs) and cancelled the moment the finger moves out or lifts.
        showState("ยังไม่เปิดควบคุม", 0xFFFFC857);
        if (!appLock.locked()) startFace();     // locked: the page loads when staff type the code (unlockApp)
        autoReturn.start();
        registerSiblingReceiver();
    }

    /** Load the Emma page -- once; after that the lock only pauses and resumes it. */
    private void startFace() {
        faceStarted = true;
        emmaFace.start(getIntent());
    }

    /** The keypad over everything (AppLock). Digits are shown as dots; the code never reaches a log. */
    private View buildLockUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setBackgroundColor(Color.rgb(6, 17, 30));
        root.setClickable(true);                 // nothing under it gets a touch
        root.setPadding(dp(48), dp(48), dp(48), dp(48));
        TextView title = text("ใส่รหัสพนักงาน", 34, Color.WHITE);
        title.setGravity(Gravity.CENTER);
        TextView sub = text("Staff code", 20, Color.rgb(150, 170, 190));
        sub.setGravity(Gravity.CENTER);
        lockDots = text("", 44, Color.WHITE);
        lockDots.setGravity(Gravity.CENTER);
        lockDots.setPadding(0, dp(28), 0, dp(12));
        lockMessage = text("", 20, 0xFFFFC857);
        lockMessage.setGravity(Gravity.CENTER);
        lockMessage.setPadding(0, 0, 0, dp(28));
        root.addView(title, matchWrap());
        root.addView(sub, matchWrap());
        root.addView(lockDots, matchWrap());
        root.addView(lockMessage, matchWrap());
        String[][] rows = {{"1", "2", "3"}, {"4", "5", "6"}, {"7", "8", "9"}, {"ลบ", "0", "ตกลง"}};
        for (String[] row : rows) {
            LinearLayout line = new LinearLayout(this);
            line.setOrientation(LinearLayout.HORIZONTAL);
            line.setGravity(Gravity.CENTER);
            for (String key : row) {
                Button b = button(key, "ตกลง".equals(key) ? Color.rgb(28, 120, 80) : Color.rgb(28, 44, 66));
                b.setTextSize("ลบ".equals(key) || "ตกลง".equals(key) ? 26 : 38);
                b.setOnClickListener(v -> lockKey(key));
                LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(dp(170), dp(130));
                p.setMargins(dp(10), dp(10), dp(10), dp(10));
                line.addView(b, p);
            }
            root.addView(line, matchWrap());
        }
        return root;
    }

    private void lockKey(String key) {
        long now = SystemClock.elapsedRealtime();
        if (appLock.waitLeftMs(now) > 0) {
            lockMessage.setText(String.format(java.util.Locale.ROOT, "ใส่ผิดหลายครั้ง รอ %d วินาที",
                    (appLock.waitLeftMs(now) + 999) / 1000));
            return;
        }
        if ("ลบ".equals(key)) {
            if (lockTyped.length() > 0) lockTyped.setLength(lockTyped.length() - 1);
        } else if ("ตกลง".equals(key)) {
            // nothing typed is no try (review 7 Dec: five empty taps by anybody started the 30 s wait, again and again)
            if (lockTyped.length() == 0) return;
            String result = appLock.tryPin(lockTyped.toString(), now);
            lockTyped.setLength(0);
            if (AppLock.OK.equals(result)) {
                lockMessage.setText("");
                lockDots.setText("");
                unlockApp();
                return;
            }
            lockMessage.setText(AppLock.WAIT.equals(result)
                    ? String.format(java.util.Locale.ROOT, "ใส่ผิดหลายครั้ง รอ %d วินาที", AppLock.WAIT_MS / 1000)
                    : "รหัสไม่ถูกต้อง");
        } else if (lockTyped.length() < AppLock.MAX_DIGITS) {
            lockTyped.append(key);
            lockMessage.setText("");
        }
        StringBuilder dots = new StringBuilder();
        for (int i = 0; i < lockTyped.length(); i++) dots.append("● ");
        lockDots.setText(dots.toString().trim());
    }

    /** The code was right: the keypad goes, and Emma loads (first time) or comes back (after the app was left). */
    private void unlockApp() {
        lockRoot.setVisibility(View.GONE);
        Log.i(TAG, "app lock: unlocked");
        if (!faceStarted) startFace();
        if (faceForeground) {
            emmaFace.onUnlocked();               // (not onActivityResume: a swallowed pause would leave her paused)
            if (array != null && !operatorVisible) array.resume();
        }
    }

    /** The app left the front: the next time it is in front the keypad asks again (owner: "ทุกครั้งที่เข้าแอพ"). */
    private void lockApp() {
        if (appLock == null || !appLock.enabled()) return;
        appLock.lock();
        lockTyped.setLength(0);
        if (lockDots != null) lockDots.setText("");
        if (lockMessage != null) lockMessage.setText("");
        if (lockRoot != null) lockRoot.setVisibility(View.VISIBLE);
    }

    private boolean appLocked() {
        return appLock != null && appLock.locked();
    }

    private View buildUi() {
        ScrollView scroll = new ScrollView(this);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER_HORIZONTAL);
        root.setPadding(dp(36), dp(48), dp(36), dp(36));
        root.setBackgroundColor(Color.rgb(6, 17, 30));

        TextView title = text("EMMA · ROBOT CONTROL", 28, Color.WHITE);
        title.setGravity(Gravity.CENTER);
        root.addView(title, matchWrap());

        TextView subtitle = text("ควบคุมหุ่นโดยตรง · ฐานล้อ แขน นิ้ว และจอย Xbox", 16, 0xFF80DFFF);
        subtitle.setGravity(Gravity.CENTER);
        root.addView(subtitle, matchWrap(0, 0, 0, 28));

        controllerText = text("จอย Xbox: ยังไม่พบ", 19, 0xFFFFC857);
        baseText = text("ฐานล้อ: กำลังตรวจ", 19, 0xFFFFC857);
        axesText = text("ก้านซ้าย  X 0.00  Y 0.00", 17, 0xFFB8C7D9);
        stateText = text("", 25, Color.WHITE);
        stateText.setGravity(Gravity.CENTER);
        root.addView(controllerText, matchWrap(0, 10, 0, 10));
        root.addView(baseText, matchWrap(0, 10, 0, 10));
        // one line: running / starting / not installed / failed + the last error
        serverText = text(server == null ? "" : server.statusLine(), 17, 0xFFB8C7D9);
        root.addView(serverText, matchWrap(0, 4, 0, 10));
        // the 8-channel direction capture: its state, and the robot-side way
        // out if it turns out to fight the face's own microphone
        arrayText = text("", 15, 0xFFB8C7D9);
        root.addView(arrayText, matchWrap(0, 2, 0, 4));
        arrayButton = button("", 0xFF31465E);
        arrayButton.setOnClickListener(v -> array.setEnabled(!array.enabled()));
        root.addView(arrayButton, matchWrap(0, 2, 0, 10));
        publishArrayStatus();
        root.addView(axesText, matchWrap(0, 10, 0, 24));
        root.addView(stateText, matchWrap(0, 18, 0, 24));

        armButton = button("เปิดควบคุมฐานล้อ", 0xFF167A58);
        armButton.setEnabled(false);
        armButton.setOnClickListener(v -> {
            if (screenArmed) {
                stopAndDisarm("ปิดควบคุมแล้ว");
            } else if (controllerConnected && baseConnected) {
                armControls();
            }
        });
        root.addView(armButton, matchWrap(0, 18, 0, 18));

        Button stop = button("■ หยุดและล็อกทันที (B)", 0xFFB3263E);
        stop.setTextSize(22);
        stop.setOnClickListener(v -> {
            // review #21: a live walk's DELETE comes from NavLauncher.escalate,
            // last, after the controller is stopped -- not from here at once
            boolean navLive = stopBodyAndNav(null, "stop_pressed", true);
            stopAndDisarm("หยุดและล็อกแล้ว", true, !navLive);
        });
        root.addView(stop, matchWrap(0, 18, 0, 20));

        TextView armTitle = text("แขนและนิ้ว", 23, Color.WHITE);
        root.addView(armTitle, matchWrap(0, 22, 0, 4));
        upperBodyText = text("แขน: ยังไม่เชื่อม", 17, 0xFFFFC857);
        root.addView(upperBodyText, matchWrap(0, 4, 0, 8));

        upperBodyButton = button("เชื่อมและเปิดแขน (X)", 0xFF16677A);
        upperBodyButton.setOnClickListener(v -> connectUpperBody());
        root.addView(upperBodyButton, matchWrap(0, 6, 0, 8));

        armGroupText = text("ชุดท่า 3 · เคยยืนยันว่าทำให้แขนยก", 18, 0xFF80DFFF);
        armGroupText.setGravity(Gravity.CENTER);
        root.addView(armGroupText, matchWrap(0, 8, 0, 4));
        LinearLayout groupRow = new LinearLayout(this);
        groupRow.setOrientation(LinearLayout.HORIZONTAL);
        Button groupDown = button("◀", 0xFF31465E);
        Button groupPlay = button("เล่น 1 รอบ (Y)", 0xFF167A58);
        Button groupUp = button("▶", 0xFF31465E);
        groupDown.setOnClickListener(v -> selectArmGroup(-1));
        groupPlay.setOnClickListener(v -> playSelectedArmGroup());
        groupUp.setOnClickListener(v -> selectArmGroup(1));
        groupRow.addView(groupDown, weightedWrap());
        groupRow.addView(groupPlay, weightedWrap());
        groupRow.addView(groupUp, weightedWrap());
        root.addView(groupRow, matchWrap(0, 4, 0, 10));

        servoText = text("ช่อง 5 · ค่าที่จะสั่ง 1500 (ไม่ใช่ตำแหน่งที่วัดได้)", 16, 0xFFB8C7D9);
        servoText.setGravity(Gravity.CENTER);
        root.addView(servoText, matchWrap(0, 8, 0, 4));
        LinearLayout servoRow = new LinearLayout(this);
        servoRow.setOrientation(LinearLayout.HORIZONTAL);
        Button channelDown = button("ช่อง −", 0xFF31465E);
        Button pulseDown = button("ค่า −40", 0xFF73551A);
        Button pulseUp = button("ค่า +40", 0xFF73551A);
        Button channelUp = button("ช่อง +", 0xFF31465E);
        channelDown.setOnClickListener(v -> selectServoChannel(-1));
        pulseDown.setOnClickListener(v -> changeServoPulse(-SERVO_PULSE_STEP));
        pulseUp.setOnClickListener(v -> changeServoPulse(SERVO_PULSE_STEP));
        channelUp.setOnClickListener(v -> selectServoChannel(1));
        servoRow.addView(channelDown, weightedWrap());
        servoRow.addView(pulseDown, weightedWrap());
        servoRow.addView(pulseUp, weightedWrap());
        servoRow.addView(channelUp, weightedWrap());
        root.addView(servoRow, matchWrap(0, 4, 0, 4));
        Button sendServo = button("ส่งค่าช่องนี้ช้า 3 วินาที", 0xFF73551A);
        sendServo.setOnClickListener(v -> sendSelectedServo());
        root.addView(sendServo, matchWrap(0, 4, 0, 8));
        Button resetArmPose = button("↺ คืนท่าพักเดิม (กลุ่ม 99)", 0xFF16677A);
        resetArmPose.setOnClickListener(v -> resetUpperBodyHome());
        root.addView(resetArmPose, matchWrap(0, 4, 0, 8));

        channelEvidenceText = text(channelEvidence(selectedServoChannel), 14, 0xFFFFC0A8);
        channelEvidenceText.setGravity(Gravity.CENTER);
        root.addView(channelEvidenceText, matchWrap(0, 2, 0, 10));

        TextView studioTitle = text("สร้างท่าใหม่ใน Emma", 20, Color.WHITE);
        studioTitle.setGravity(Gravity.CENTER);
        root.addView(studioTitle, matchWrap(0, 14, 0, 4));
        poseDraftText = text("", 15, 0xFFB8C7D9);
        poseDraftText.setGravity(Gravity.CENTER);
        root.addView(poseDraftText, matchWrap(0, 2, 0, 6));
        LinearLayout frameMsRow = new LinearLayout(this);
        frameMsRow.setOrientation(LinearLayout.HORIZONTAL);
        Button frameMsDown = button("◀", 0xFF31465E);
        Button frameMsUp = button("▶", 0xFF31465E);
        frameMsText = text("", 15, 0xFF80DFFF);
        frameMsText.setGravity(Gravity.CENTER);
        frameMsDown.setOnClickListener(v -> stepFrameMs(-1));
        frameMsUp.setOnClickListener(v -> stepFrameMs(1));
        frameMsRow.addView(frameMsDown, weightedWrap());
        frameMsRow.addView(frameMsText, weightedWrap());
        frameMsRow.addView(frameMsUp, weightedWrap());
        root.addView(frameMsRow, matchWrap(0, 2, 0, 4));
        LinearLayout studioRow = new LinearLayout(this);
        studioRow.setOrientation(LinearLayout.HORIZONTAL);
        Button captureFrame = button("จำคีย์เฟรม", 0xFF73551A);
        Button playDraft = button("เล่นร่างท่า", 0xFF167A58);
        Button clearDraft = button("ล้างร่าง", 0xFF653142);
        captureFrame.setOnClickListener(v -> captureDraftFrame());
        playDraft.setOnClickListener(v -> playDraftMotion());
        clearDraft.setOnClickListener(v -> clearDraftMotion());
        studioRow.addView(captureFrame, weightedWrap());
        studioRow.addView(playDraft, weightedWrap());
        studioRow.addView(clearDraft, weightedWrap());
        root.addView(studioRow, matchWrap(0, 4, 0, 8));
        publishDraftStatus();

        buildBodyNavControls(root);

        armCommandText = text("ยังไม่ได้ส่งคำสั่งแขน", 15, 0xFFB8C7D9);
        armCommandText.setGravity(Gravity.CENTER);
        root.addView(armCommandText, matchWrap(0, 4, 0, 8));
        TextView armHelp = text(
                "ซ้าย/ขวา = เลือกชุดท่า · Y = เล่นหนึ่งรอบ · B = ส่ง #STOP และล็อก\n" +
                "บอร์ดมี 26 กลุ่ม แต่ยืนยันผลจริงแล้วเฉพาะกลุ่ม 3 ว่ายกแขน; " +
                "ช่อง 1–20 ยังไม่มีผังนิ้วครบ จึงแสดงเลขช่องตามจริง\n" +
                "คืนท่าพักใช้กลุ่ม 99 ตามตัวอย่าง SDK ผู้ขาย และล้างค่าทดลองชั่วคราว\n" +
                "ร่างท่าเก็บใน Emma และไม่เขียนทับกลุ่มเดิมบนบอร์ด",
                15, 0xFFFFC0A8);
        armHelp.setLineSpacing(0, 1.15f);
        root.addView(armHelp, matchWrap(0, 8, 0, 12));

        TextView help = text(
                "วิธีใช้\n1. ปล่อยปุ่มหยุดฉุกเฉินด้านหลังให้เด้งขึ้น\n" +
                "2. จับคู่จอย Xbox กับ Android ของหุ่น\n" +
                "3. กด A หรือแตะเปิดควบคุม แล้วใช้ก้านซ้าย\n\n" +
                "คืนก้านกลาง · จอยหลุด · แอปหลุดโฟกัส = หยุด\n" +
                "ปุ่ม B = หยุดและล็อก · เดินหน้า/ถอยตรวจลิดาร์ 0.15 ม.",
                16, 0xFFB8C7D9);
        help.setLineSpacing(0, 1.15f);
        root.addView(help, matchWrap(0, 16, 0, 0));
        scroll.addView(root);
        return scroll;
    }

    /** Body or nav state changed: tell the page. (This used to raise or drop
     *  the SafetyBar too; the bar was removed on the owner's call, 10 Oct.) */
    private void publishBodyNavStatusSoon() {
        ui.post(this::publishBodyNavStatus);
    }

    private void bodyOrNavChanged(boolean bodyChanged) {
        if (emmaFace != null) {
            if (bodyChanged) emmaFace.bodyChanged();
            else emmaFace.navChanged();
        }
        publishBodyNavStatusSoon();
    }

    /**
     * Every stop path calls BOTH -- the SafetyBar, gamepad B, the operator
     * STOP, the bridge stops, the app pausing, focus loss, opening the operator
     * screen and the app closing. Nav first: its cancel token is what keeps a launch that
     * is still behind the arm rest from ever reaching su; the body stop then
     * wakes that rest wait. Both set their latch on this thread.
     *
     * Returns whether a walk (this app's, or a PC run the poller sees) was
     * live when the stop was pressed: NavLauncher.escalate then owns the board
     * DELETE, in order (review #21).
     */
    private boolean stopBodyAndNav(String bodyReason, String navReason, boolean explicit) {
        // the gamepad's drive with her face up ends with every stop (review 30 Nov: the page's red stop left it pulsing)
        if (faceDrive) stopFaceDrive("หยุดแล้ว — ปิดขับด้วยจอย");
        boolean navWasActive = nav != null && nav.stop(navReason, explicit);
        if (body != null) body.stop(bodyReason);
        return navWasActive;
    }

    // ---- sibling takeover (24 Nov 2026) ------------------------------------------
    // Tonight `am start` of Emma Ceremony paused Emma Event; the pause latched Event's arm and
    // walk for 60 s (a loss of control, as it should be), Event's status link stayed open in the
    // background and kept reporting stop_latch_s, and the server's _app_latched refused the
    // ceremony's opening until Event was force-stopped by adb. Every pause still stops and still
    // latches at once; when the app that came in front straight from this one is a sibling Emma
    // app (it says so at its onStart, with its identity shared and our signature), the latch
    // THAT pause set is lowered back to what it was before -- a B pressed earlier keeps its own
    // 60 s, and any other stop since keeps the latch (NavRules.siblingTakeover has every rule).

    /** Before a foreground-loss stop: the first of a run of them keeps the latches as they were;
     *  a later one checks that no other stop set a latch in between. */
    private void noteForegroundLoss() {
        if (body == null || nav == null) return;
        if (foregroundLostAt == 0L) {
            foregroundLostAt = SystemClock.elapsedRealtime();
            bodyLatchBeforeLoss = body.latchUntil();
            navLatchBeforeLoss = nav.latchUntil();
            otherStopSinceLoss = false;
            stoppedSinceLoss = false;
        } else if (body.latchSets() != bodyLatchSetsAtLoss || nav.latchSets() != navLatchSetsAtLoss) {
            otherStopSinceLoss = true;
        }
    }

    /** After it: the latches this loss set, counted. */
    private void noteLossLatched() {
        if (foregroundLostAt == 0L || body == null || nav == null) return;
        bodyLatchSetsAtLoss = body.latchSets();
        navLatchSetsAtLoss = nav.latchSets();
    }

    private void registerSiblingReceiver() {
        // Android 14+ only: before it a broadcast cannot say who sent it, and the latch stays
        if (Build.VERSION.SDK_INT < 34) return;
        siblingReceiver = new BroadcastReceiver() {
            @Override public void onReceive(Context context, Intent intent) {
                if (intent == null || !SIBLING_IN_FRONT.equals(intent.getAction())) return;
                siblingInFront(Build.VERSION.SDK_INT >= 34 ? getSentFromPackage() : null);
            }
        };
        try {
            registerReceiver(siblingReceiver, new IntentFilter(SIBLING_IN_FRONT), Context.RECEIVER_EXPORTED);
        } catch (RuntimeException e) {
            Log.w(TAG, "sibling receiver not registered: a sibling taking over keeps this app's pause latch", e);
            siblingReceiver = null;
        }
    }

    /** onStart: this app is coming in front. FLAG_RECEIVER_FOREGROUND so it reaches the paused
     *  sibling before that sibling's onStop (which comes after this app has drawn). */
    private void tellSiblingsInFront() {
        if (Build.VERSION.SDK_INT < 34) return;
        Bundle options = BroadcastOptions.makeBasic().setShareIdentityEnabled(true).toBundle();
        for (String sibling : siblingPackages()) {
            Intent front = new Intent(SIBLING_IN_FRONT).setPackage(sibling)
                    .addFlags(Intent.FLAG_RECEIVER_FOREGROUND);
            try {
                sendBroadcast(front, null, options);
            } catch (RuntimeException e) {
                Log.w(TAG, "could not tell " + sibling + " this app is in front", e);
            }
        }
    }

    private void siblingInFront(String sender) {
        boolean signed;
        try {
            signed = sender != null && getPackageManager().checkSignatures(getPackageName(), sender)
                    == PackageManager.SIGNATURE_MATCH;
        } catch (RuntimeException e) {
            signed = false;
        }
        boolean otherStop = otherStopSinceLoss || body == null || nav == null
                || body.latchSets() != bodyLatchSetsAtLoss || nav.latchSets() != navLatchSetsAtLoss;
        if (!signed || !NavRules.siblingTakeover(sender, getPackageName(), siblingPackages(), foregroundLostAt,
                SystemClock.elapsedRealtime(), stoppedSinceLoss, faceForeground, otherStop)) {
            Log.i(TAG, "sibling in front (" + sender + "): this app's stop latch stays");
            return;
        }
        foregroundLostAt = 0L;                 // one takeover, one lift
        body.liftLatchTo(bodyLatchBeforeLoss);
        nav.liftLatchTo(navLatchBeforeLoss);
        Log.i(TAG, sender + " took the foreground from this app: its pause's stop latch lifted (the stop stands)");
        bodyOrNavChanged(true);                // the page re-reads: stop_latch_s reaches the server
        bodyOrNavChanged(false);
    }

    // ---- EmmaFace.Bridge (UI thread, cached state only) ----------------------

    @Override public void armGreeting() {
        requestArmGreeting();
    }

    @Override public String bodyList() {
        return body.list();
    }

    @Override public String bodyStatus() {
        return body.status();
    }

    @Override public String bodyStop() {
        stopBodyAndNav(null, "stop_pressed", true);
        return "{\"accepted\":true}";
    }

    @Override public String bodyGesture(String id) {
        return body.request(id);
    }

    @Override public String bodySpeech(String id) {
        return body.requestSpeech(id);
    }

    @Override public String bodyLook(int pan, int tilt) {
        return body.look(pan, tilt);
    }

    @Override public String bodyPageant(boolean start) {
        if (!start) return body.endPageant();
        // the pageant may come up while the gamepad drives (owner 30 Nov ~19:00, card 1's exception): its own request
        // passes "navigating" -- every other gesture still waits for still wheels (navBlock, faceDriveHeld)
        boolean before = pageantWithDrive;
        pageantWithDrive = faceDrive || before;
        String ack = body.requestPageant();
        // refused (busy: the last wave still up or coming down) = as it was -- that wave keeps its exception
        if (ack == null || !ack.contains("\"accepted\":true")) pageantWithDrive = before && pageantUp();
        return ack;
    }

    @Override public String navPlaces() {
        return nav.places();
    }

    @Override public String navStatus() {
        String status = nav.status();
        // the event-day apps say whether the gamepad drives with her face up (faceDrive): the server's arm gate
        // and its walks read it (robot_face_link.hand_drive). The sales app's status is as it was.
        if (!EmmaFace.playsPageant(this)) return status;
        try {
            return new JSONObject(status).put("hand_drive", faceDriveState()).toString();
        } catch (Exception e) {
            return status;
        }
    }

    @Override public String navGo(String placeId, String origin) {
        // tap/voice only: "auto" is AutoReturn's, after its warning was on
        // screen. EmmaFace's NAV_GO shape already says so; this is the
        // second lock on the same door.
        if (!NavRules.pageOrigin(origin)) return "{\"accepted\":false,\"reason\":\"bad_request\",\"run_id\":null}";
        return nav.go(placeId, origin);
    }

    /** emma-nav:auto -- the auto-return state for the face's banner. */
    @Override public String navAuto() {
        return autoReturn.json();
    }

    /** emma-nav:auto:shown -- the warning banner is on screen now. */
    @Override public String navAutoShown() {
        autoReturn.shown();
        return autoReturn.json();
    }

    /** emma-nav:auto:stay -- "อยู่ต่อ" / "รับทราบ". */
    @Override public String navAutoStay() {
        autoReturn.stay();
        return autoReturn.json();
    }

    /** emma-nav:activity:* -- a call started or ended, somebody spoke in it.
     *  Can only hold a walk back, never start one. */
    @Override public String navActivity(String kind) {
        autoReturn.activity(kind);
        return autoReturn.json();
    }

    @Override public String navStop() {
        stopBodyAndNav(null, "stop_pressed", true);
        return "{\"accepted\":true}";
    }

    /** Review #14: the WebView renderer died and EmmaFace is rebuilding the
     *  page. The page was the conversation that asked for whatever is moving;
     *  nobody can answer for it now, so the walk and the arm stop -- as loss of
     *  control, not as a STOP somebody pressed (that reason would lie in the
     *  turn log, the way review #26 found for the other stop paths). */
    @Override public void pageLost() {
        stopBodyAndNav("not_foreground", "app_lost", false);
    }

    /** Typed on the operator screen; read by the trusted page once on ready
     *  for face_hello. Never in a URL. */
    @Override public String faceToken() {
        try {
            return new JSONObject().put("token",
                    getSharedPreferences(BodyController.PREFS, MODE_PRIVATE).getString(FACE_TOKEN, ""))
                    .toString();
        } catch (Exception e) {
            return "{\"token\":\"\"}";
        }
    }

    /** ARRAY_MIC: the page asks before it opens its own mic (ArrayListener). */
    @Override public String micState() {
        return array == null ? ArrayListener.NO_ARRAY_STATE : array.micState();
    }

    /** ARRAY_MIC: the page takes its mic; the array stays closed until the app restarts. */
    @Override public String micRelease() {
        return array == null ? ArrayListener.NO_ARRAY_STATE : array.micRelease("page");
    }

    /** ARRAY_MIC: the page takes its mic for one call. */
    @Override public String micHold(String kind) {
        return array == null ? ArrayListener.NO_ARRAY_STATE : array.micHold(kind);
    }

    /** ARRAY_MIC: the page's call mic is stopped (or a page loaded): the app may capture again. */
    @Override public String micFree() {
        return array == null ? ArrayListener.NO_ARRAY_STATE : array.micFree();
    }

    /** The end of the ceremony (owner 9 Nov 2026: "อันนี้ทำแยกกับอันเดิมนะ ไม่งั้นจะปนกัน"): the
     *  server's open_app, relayed by the ceremony app's own page, opens Emma Event. Through
     *  the PackageManager's launch intent, no su: this app is the one on screen, and a
     *  foreground activity may start another's (BootReceiver needs su only because a
     *  receiver is background). The ceremony app alone -- the sales and event builds answer
     *  not_ceremony_app -- and Emma Event alone (EmmaFace passes its own literal). This app
     *  then finishes itself (the call, the mic, the array, its status link go with it --
     *  see below), and Emma Event would stop it with its other sibling before it takes the arm
     *  anyway (stopConflictingVendorApp). Not installed -- or not visible to this package: the
     *  ceremony build's manifest declares the <queries> that makes it so. */
    @Override public String openApp(String app) {
        // ...and the other way (owner 26 Nov 2026, the cards page's "เปิดแอป Emma Ceremony"): after a boot the robot
        // is in Emma Event (BootReceiver); Emma Event opens Emma Ceremony, and leaves the same way. Each app opens the
        // other one only; the sales build answers not_ceremony_app as before.
        String target;
        if (EmmaFace.isCeremonyApp(this)) target = "event".equals(app) ? EmmaFace.EVENT_PACKAGE : null;
        else if (EmmaFace.isEventApp(this)) target = "ceremony".equals(app) ? EmmaFace.CEREMONY_PACKAGE : null;
        else return openRefusal("not_ceremony_app");
        if (target == null) return openRefusal("unknown_app");
        Intent launch = getPackageManager().getLaunchIntentForPackage(target);
        if (launch == null) return openRefusal("not_installed");
        launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            startActivity(launch);
        } catch (RuntimeException e) {          // ActivityNotFoundException, SecurityException
            Log.w(TAG, "could not open " + target, e);
            return openRefusal("launch_failed");
        }
        Log.i(TAG, "opened " + target + ": the robot handed over to the other app");
        // ...and this app LEAVES, not just pauses (review of the split, 9 Nov): paused, its face
        // page kept its status link and kept reporting the 60 s latch a pause sets
        // (NavLauncher.stop, BodyController.stop) -- the server's _app_latched reads every live
        // face, so Emma Event's first walk and its walk-up-to-guests were refused for a minute,
        // or for as long as Android froze the background WebView. Finished, the WebView and its
        // link go. Posted: this runs inside the page's prompt, which must answer first.
        ui.post(this::finishAndRemoveTask);
        return "{\"accepted\":true}";
    }

    private static String openRefusal(String reason) {
        return "{\"accepted\":false,\"reason\":\"" + reason + "\"}";
    }

    /** The speaker's media volume (speaker_volume, 22 Dec 2026; robot 22 Dec 14:46 a guest: "громкость маленькая").
     *  `kind` is EmmaFace's literal; the new level is VolumeRules' (floor, step, top) -- nothing from the page but the
     *  level its own call started with ("set"). Answers {"ok", "level", "max", "before"}: `level` read back AFTER the
     *  change, so "louder" at the top says so (level == before). Never throws: a level the system refuses
     *  (do-not-disturb) answers ok false. Any app of the three: the Event/Ceremony level of applyAppVolume is set again
     *  only when the app comes back to the front. */
    @Override public String volume(String kind, int level) {
        try {
            AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            if (am == null) return "{\"ok\":false,\"reason\":\"no_audio\"}";
            int max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
            int before = am.getStreamVolume(AudioManager.STREAM_MUSIC);
            if (!"get".equals(kind)) {
                int want = VolumeRules.target(kind, before, max, level);
                if (want < 0) return "{\"ok\":false,\"reason\":\"bad_request\"}";
                if (want != before) am.setStreamVolume(AudioManager.STREAM_MUSIC, want, 0);
            }
            int after = am.getStreamVolume(AudioManager.STREAM_MUSIC);
            if (after != before) Log.i(TAG, "speaker volume " + kind + ": " + before + " -> " + after + " of " + max);
            if ("set".equals(kind)) {
                ui.removeCallbacks(volumeBack);              // the page put its call's level back itself
                volumeBase = -1;
                volumeVoiceLevel = -1;
            } else if (!"get".equals(kind)) {
                if (volumeBase < 0) volumeBase = before;     // the level before the FIRST voice change
                volumeVoiceLevel = after;
                ui.removeCallbacks(volumeBack);
                ui.postDelayed(volumeBack, VolumeRules.BACK_AFTER_MS);
            }
            return new JSONObject().put("ok", true).put("level", after).put("max", max).put("before", before).toString();
        } catch (RuntimeException | org.json.JSONException e) {
            Log.w(TAG, "speaker volume not set", e);
            return "{\"ok\":false,\"reason\":\"refused\"}";
        }
    }

    /** The level before the first voice change the page has not put back yet (-1: none), and the level the guest's
     *  words left it at. Main thread only (the bridge's prompts and the handler). */
    private int volumeBase = -1;
    private int volumeVoiceLevel = -1;

    /** The app's backstop for the page's put-back (VolumeRules.BACK_AFTER_MS): a level the guest's words raised comes
     *  back even when the page never ended its call -- and only while nobody has changed it since (putBack). */
    private final Runnable volumeBack = new Runnable() {
        @Override public void run() {
            int base = volumeBase, voice = volumeVoiceLevel;
            volumeBase = -1;
            volumeVoiceLevel = -1;
            try {
                AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
                if (am == null) return;
                int now = am.getStreamVolume(AudioManager.STREAM_MUSIC);
                if (!VolumeRules.putBack(base, voice, now)) return;
                am.setStreamVolume(AudioManager.STREAM_MUSIC, base, 0);
                Log.i(TAG, "speaker volume back: " + now + " -> " + base);
            } catch (RuntimeException e) {
                Log.w(TAG, "speaker volume not put back", e);
            }
        }
    };

    // ---- operator screen: voice body + navigation --------------------------------

    private void buildBodyNavControls(LinearLayout root) {
        TextView title = text("ท่าทางด้วยเสียงและการนำทาง (ตั้งค่าบนหุ่น)", 20, Color.WHITE);
        title.setGravity(Gravity.CENTER);
        root.addView(title, matchWrap(0, 18, 0, 4));
        TextView sides = text("ซ้าย/ขวาของท่าทาง = ของตัวหุ่นเอง: แขนซ้ายของหุ่น (ขวามือเราเมื่อยืนหน้าหุ่น)",
                14, 0xFFFFC0A8);
        sides.setGravity(Gravity.CENTER);
        root.addView(sides, matchWrap(0, 2, 0, 6));

        bodyEnabledButton = button("", 0xFF31465E);
        bodyEnabledButton.setOnClickListener(v -> body.setEnabled(!body.enabled()));
        root.addView(bodyEnabledButton, matchWrap(0, 4, 0, 4));
        directionKnownButton = button("", 0xFF31465E);
        directionKnownButton.setOnClickListener(v -> body.setAllowDirectionKnown(!body.allowDirectionKnown()));
        root.addView(directionKnownButton, matchWrap(0, 4, 0, 4));
        navEnabledButton = button("", 0xFF31465E);
        navEnabledButton.setOnClickListener(v -> nav.setEnabled(!nav.enabled()));
        root.addView(navEnabledButton, matchWrap(0, 4, 0, 4));
        armRestButton = button("", 0xFF31465E);
        armRestButton.setOnClickListener(v -> {
            nav.setRequireArmRest(!nav.requireArmRest());
            publishBodyNavStatus();
        });
        root.addView(armRestButton, matchWrap(0, 4, 0, 8));

        // Owner 10 Oct: "ทำงานเสร็จก็ให้เข้าไปชาร์จที่แท่น". Off by default;
        // the idle time steps with ◀ ▶ (no dialog: a dialog takes window
        // focus, and focus loss is a stop path).
        autoReturnButton = button("", 0xFF31465E);
        autoReturnButton.setOnClickListener(v -> autoReturn.setEnabled(!autoReturn.enabled()));
        root.addView(autoReturnButton, matchWrap(0, 4, 0, 4));
        LinearLayout idleRow = new LinearLayout(this);
        idleRow.setOrientation(LinearLayout.HORIZONTAL);
        Button idleDown = button("◀", 0xFF31465E);
        Button idleUp = button("▶", 0xFF31465E);
        autoIdleText = text("", 15, 0xFF80DFFF);
        autoIdleText.setGravity(Gravity.CENTER);
        idleDown.setOnClickListener(v -> autoReturn.stepIdle(-1));
        idleUp.setOnClickListener(v -> autoReturn.stepIdle(1));
        idleRow.addView(idleDown, weightedWrap());
        idleRow.addView(autoIdleText, weightedWrap());
        idleRow.addView(idleUp, weightedWrap());
        root.addView(idleRow, matchWrap(0, 4, 0, 8));

        // The voice channel allow-list is toggled for the channel selected
        // above, so its camera evidence (channelEvidence) is on screen beside it.
        voiceChannelButton = button("", 0xFF73551A);
        voiceChannelButton.setOnClickListener(v -> {
            int channel = selectedServoChannel;
            body.setVoiceChannel(channel, !body.voiceChannels().contains(channel));
            publishServoSelection();
        });
        root.addView(voiceChannelButton, matchWrap(0, 4, 0, 2));
        voiceChannelsText = text("", 14, 0xFFB8C7D9);
        voiceChannelsText.setGravity(Gravity.CENTER);
        root.addView(voiceChannelsText, matchWrap(0, 2, 0, 8));

        // No dialog for picking the id: a dialog takes window focus, and focus
        // loss is a stop path that latches the arm and the walk.
        LinearLayout targetRow = new LinearLayout(this);
        targetRow.setOrientation(LinearLayout.HORIZONTAL);
        Button targetDown = button("◀", 0xFF31465E);
        Button targetUp = button("▶", 0xFF31465E);
        poseTargetText = text("", 15, 0xFF80DFFF);
        poseTargetText.setGravity(Gravity.CENTER);
        targetDown.setOnClickListener(v -> selectPoseTarget(-1));
        targetUp.setOnClickListener(v -> selectPoseTarget(1));
        targetRow.addView(targetDown, weightedWrap());
        targetRow.addView(poseTargetText, weightedWrap());
        targetRow.addView(targetUp, weightedWrap());
        root.addView(targetRow, matchWrap(0, 4, 0, 4));
        Button savePose = button("บันทึกร่างนี้เป็นท่า…", 0xFF167A58);
        savePose.setOnClickListener(v -> saveDraftAsPose());
        root.addView(savePose, matchWrap(0, 4, 0, 8));

        LinearLayout latchRow = new LinearLayout(this);
        latchRow.setOrientation(LinearLayout.HORIZONTAL);
        Button clearBodyLatch = button("ล้างการล็อกท่าทาง", 0xFF653142);
        Button clearNavLatch = button("ล้างการล็อกการเดิน", 0xFF653142);
        clearBodyLatch.setOnClickListener(v -> body.clearLatch());
        clearNavLatch.setOnClickListener(v -> nav.clearLatch());
        latchRow.addView(clearBodyLatch, weightedWrap());
        latchRow.addView(clearNavLatch, weightedWrap());
        root.addView(latchRow, matchWrap(0, 4, 0, 8));

        Button check = button("ตรวจระบบนำทาง (ไม่ขยับ)", 0xFF16677A);
        check.setOnClickListener(v -> {
            navCheckText.setText("กำลังตรวจ…");
            nav.check(() -> ui.post(() -> navCheckText.setText(nav.checkResult())));
        });
        root.addView(check, matchWrap(0, 4, 0, 2));
        navCheckText = text("", 12, 0xFFB8C7D9);
        navCheckText.setTypeface(Typeface.MONOSPACE);
        root.addView(navCheckText, matchWrap(0, 2, 0, 8));

        faceTokenInput = new EditText(this);
        faceTokenInput.setHint("face token (ROBOT_FACE_TOKEN ของเซิร์ฟเวอร์)");
        faceTokenInput.setTextColor(Color.WHITE);
        faceTokenInput.setHintTextColor(0xFF728392);
        faceTokenInput.setSingleLine(true);
        faceTokenInput.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        root.addView(faceTokenInput, matchWrap(0, 4, 0, 2));
        Button saveToken = button("บันทึก face token", 0xFF31465E);
        saveToken.setOnClickListener(v -> {
            String token = faceTokenInput.getText().toString().trim();
            getSharedPreferences(BodyController.PREFS, MODE_PRIVATE).edit().putString(FACE_TOKEN, token).apply();
            faceTokenInput.setText("");      // never shown back, like WS_TOKEN
            updateArmCommand(token.isEmpty() ? "ล้าง face token แล้ว" : "บันทึก face token แล้ว", 0xFF5EE6A8);
        });
        root.addView(saveToken, matchWrap(0, 4, 0, 4));

        bodyNavText = text("", 14, 0xFFB8C7D9);
        bodyNavText.setGravity(Gravity.CENTER);
        root.addView(bodyNavText, matchWrap(0, 4, 0, 8));
        publishBodyNavStatus();
    }

    private void publishServerStatus() {
        ui.post(() -> {
            if (serverText == null || server == null) return;
            ServerRules.State state = server.state();
            serverText.setText(server.statusLine());
            serverText.setTextColor(state == ServerRules.State.RUNNING ? 0xFF5EE6A8
                    : state == ServerRules.State.OFF ? 0xFFB8C7D9
                    : state == ServerRules.State.FAILED ? 0xFFFF5F73 : 0xFFFFC857);
        });
    }

    private void publishArrayStatus() {
        ui.post(() -> {
            if (arrayText == null || array == null) return;
            arrayText.setText(array.statusLine());
            arrayText.setTextColor(array.statusColor());
            arrayButton.setText("ฟังทิศเสียงด้วยไมค์ 8 ช่อง: " + onOff(array.enabled()));
        });
    }

    private static String onOff(boolean value) {
        return value ? "เปิด" : "ปิด";
    }

    private void publishBodyNavStatus() {
        ui.post(() -> {
            if (bodyEnabledButton == null || body == null || nav == null || autoReturn == null) return;
            bodyEnabledButton.setText("สั่งท่าทางด้วยเสียง: " + onOff(body.enabled()));
            directionKnownButton.setText("เปิดท่าที่ยังไม่ทดสอบทิศ: " + onOff(body.allowDirectionKnown()));
            navEnabledButton.setText("ฟังก์ชันนำทาง: " + onOff(nav.enabled()));
            // review2 #7: off = the launcher is not told the arms rest, so it
            // refuses every leg through a door (arms_not_rest)
            armRestButton.setText("เก็บแขนก่อนเดิน: " + onOff(nav.requireArmRest())
                    + (nav.requireArmRest() ? "" : " · ไม่เก็บแขน: ต้องเห็นว่าแขนแนบตัวก่อนกดเดิน"));
            autoReturnButton.setText("กลับแท่นเองเมื่อว่าง: " + onOff(autoReturn.enabled()));
            autoIdleText.setText("ว่างนาน " + autoReturn.idleS() + " วินาที แล้วกลับแท่น (เตือนบนจอ "
                    + NavRules.AUTO_WARN_MS / 1000 + " วิก่อนออก)");
            String id = BodyGestures.IDS[poseTargetIndex];
            poseTargetText.setText(id + " · " + body.effectiveStatus(id));
            // review2 #25: su stopped answering -- the app no longer piles up
            // stuck root children; staff are told to reboot instead
            bodyNavText.setText("ท่าทาง: " + (body.latched() ? "ล็อกอยู่" : "ไม่ล็อก")
                    + " · การเดิน: " + (nav.latched() ? "ล็อกอยู่" : "ไม่ล็อก")
                    + (nav.suWedged() ? "\nsu ไม่ตอบสนอง — สถานะการเดินอ่านไม่ได้ ให้รีบูตหุ่น" : "")
                    + "\n" + autoReturn.operatorLine());
            voiceChannelsText.setText("ช่องที่ท่าเสียงใช้ได้: " + body.voiceChannels());
            voiceChannelButton.setText("ช่อง " + selectedServoChannel + " ใช้กับท่าเสียง: "
                    + (body.voiceChannels().contains(selectedServoChannel) ? "อนุญาต" : "ไม่อนุญาต"));
        });
    }

    /** Only ids a pose may be recorded for: needs_mapping or direction_known. */
    private void selectPoseTarget(int delta) {
        int n = BodyGestures.IDS.length;
        int next = poseTargetIndex;
        for (int i = 0; i < n; i++) {
            next = (next + delta + n) % n;
            String status = BodyGestures.builtInStatus(BodyGestures.IDS[next]);
            if (BodyGestures.NEEDS_MAPPING.equals(status) || BodyGestures.DIRECTION_KNOWN.equals(status)) break;
        }
        poseTargetIndex = next;
        publishBodyNavStatus();
    }

    private void saveDraftAsPose() {
        String id = BodyGestures.IDS[poseTargetIndex];
        String refusal = body.savePose(id, motionDraft.frames(), motionDraft.playedSinceEdit());
        if (refusal == null) updateArmCommand("บันทึกร่างเป็นท่า " + id + " แล้ว", 0xFF5EE6A8);
        else updateArmCommand("บันทึกไม่ได้: " + refusal, 0xFFFF5F73);
        publishBodyNavStatus();
    }

    private TextView text(String value, int sp, int colour) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(sp);
        view.setTextColor(colour);
        return view;
    }

    private Button button(String value, int colour) {
        Button view = new Button(this);
        view.setText(value);
        view.setTextColor(Color.WHITE);
        view.setTextSize(18);
        view.setPadding(dp(22), dp(16), dp(22), dp(16));
        view.setBackgroundColor(colour);
        return view;
    }

    private LinearLayout.LayoutParams matchWrap() {
        return matchWrap(0, 0, 0, 0);
    }

    private LinearLayout.LayoutParams matchWrap(int l, int t, int r, int b) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        p.setMargins(dp(l), dp(t), dp(r), dp(b));
        return p;
    }

    private LinearLayout.LayoutParams weightedWrap() {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        p.setMargins(dp(3), 0, dp(3), 0);
        return p;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    @Override
    protected void onStart() {
        super.onStart();
        tellSiblingsInFront();
    }

    @Override
    protected void onResume() {
        super.onResume();
        hideSystemBars();
        faceForeground = true;
        if (windowFocused) foregroundLostAt = 0L;   // fully in front again
        if (nav != null) nav.resume();     // the poller sees a PC run while we are in front
        // back in front: whoever brought it back is here -- the count restarts
        if (autoReturn != null) autoReturn.activity("resume");
        if (server != null) server.resume();   // start the on-robot server now, then watch it
        inputManager.registerInputDeviceListener(this, ui);
        scanControllers();
        if (operatorVisible) refreshBaseStatus();   // only the operator screen touches the chassis / Aobo
        // locked (AppLock): the page and the array wait for the code -- unlockApp resumes them
        if (emmaFace != null && !appLocked()) emmaFace.onActivityResume();
        if (array != null && !operatorVisible && !appLocked()) array.resume();
        if (appVolumeDue) {
            appVolumeDue = false;
            applyAppVolume();
        }
    }

    /** The robot's media volume as this app wants it (owner 30 Nov 2026: "เวลาเปิด emma ceremony ให้หุ่นเสียงเต็มเลย แต่
     *  event เสียงครึ่งเดียวพอ"): Emma Ceremony = the speaker's top, Emma Event = half of it, the sales app = nothing set
     *  (its level is whatever the robot has). STREAM_MUSIC: the face's WebView plays her voice and the recorded lines as
     *  media. The ceremony handing over to Event (open_app) brings Event back from behind = its half again. Never
     *  throws: a level the system refuses (do-not-disturb) is logged and the app goes on. */
    private void applyAppVolume() {
        Float share = appVolumeShare(this);
        if (share == null) return;
        try {
            AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            if (am == null) return;
            int max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC);
            int want = appVolumeLevel(max, share);
            am.setStreamVolume(AudioManager.STREAM_MUSIC, want, 0);
            Log.i(TAG, "app volume: " + want + " of " + max + " (" + getPackageName() + ")");
        } catch (RuntimeException e) {
            Log.w(TAG, "app volume not set", e);
        }
    }

    /** The share of the speaker's top this app sets: 1.0 Emma Ceremony, 0.5 Emma Event, null = the sales app sets none. */
    static Float appVolumeShare(Context context) {
        if (EmmaFace.isCeremonyApp(context)) return 1.0f;
        if (EmmaFace.isEventApp(context)) return 0.5f;
        return null;
    }

    /** `share` of `max` steps, rounded, never 0 (a silent robot is a broken robot to the room) and never over `max`. */
    static int appVolumeLevel(int max, float share) {
        return Math.max(1, Math.min(max, Math.round(max * share)));
    }

    @Override
    protected void onPause() {
        faceForeground = false;
        startHeld = false;
        noteForegroundLoss();
        stopBodyAndNav("not_foreground", "not_foreground", false);
        noteLossLatched();
        if (nav != null) nav.pause();
        stopAndDisarm("แอปไม่ได้อยู่ด้านหน้า — หยุดแล้ว");
        inputManager.unregisterInputDeviceListener(this);
        if (emmaFace != null) emmaFace.onActivityPause();
        if (array != null) array.pause();      // never a mic behind another screen
        // the watchdog rests; the server itself keeps serving the page
        if (server != null) server.pause();
        super.onPause();
    }

    @Override
    protected void onStop() {
        // EmmaFace swallows the pause its own permission dialog causes (that
        // pause used to close the face scan / end the call that asked). If the
        // app is actually left while the dialog is up, this is where the page
        // finally hears it.
        if (emmaFace != null) emmaFace.onActivityStop();
        // Home, the launcher, Recents or any other app came in between: a sibling tapped after
        // that is not the cause of the pause, and the pause's latch stays (NavRules.siblingTakeover)
        stoppedSinceLoss = true;
        appVolumeDue = true;                     // back in front from elsewhere = this app's level again
        lockApp();                               // left the app: the code again next time (AppLock)
        super.onStop();
    }

    @Override
    protected void onDestroy() {
        if (siblingReceiver != null) {
            try {
                unregisterReceiver(siblingReceiver);
            } catch (RuntimeException ignored) {
                // never registered after all: nothing to undo
            }
            siblingReceiver = null;
        }
        if (autoReturn != null) autoReturn.stop();
        ui.removeCallbacks(volumeBack);
        volumeBack.run();                        // the app is going: a voice-raised level does not outlive it
        stopBodyAndNav("not_foreground", "app_lost", false);
        stopAndDisarm("ปิดแอป — หยุดแล้ว");
        if (body != null) body.shutdown();
        if (nav != null) nav.shutdown();
        if (server != null) server.shutdown();   // the watchdog only: the server outlives the app
        if (array != null) array.shutdown();
        if (emmaFace != null) emmaFace.onActivityDestroy();
        if (upperBody != null) {
            upperBody.disconnect();
            upperBody.release();     // review2 #10: the USB detach receiver
        }
        disconnectSdk();
        io.shutdownNow();
        faceScanIo.shutdownNow();
        faceVelIo.shutdownNow();
        super.onDestroy();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        windowFocused = hasFocus;
        if (hasFocus) hideSystemBars();     // a dialog or the shade brought them back
        if (hasFocus && faceForeground) foregroundLostAt = 0L;   // fully in front again
        if (!hasFocus) {
            startHeld = false;   // a missed START key-up must not latch the staff toggle open
            noteForegroundLoss();
            stopBodyAndNav("not_foreground", "not_foreground", false);
            noteLossLatched();
            stopAndDisarm("หน้าจอเสียโฟกัส — หยุดแล้ว");
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        // (not loaded yet behind the lock: startFace reads getIntent(), this one, when the code is typed)
        if (emmaFace != null && faceStarted) emmaFace.onNewIntent(intent);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        if (emmaFace != null) emmaFace.onRequestPermissionsResult(requestCode, results);
    }

    /** Full screen, like every reception robot's face (owner, 10 Oct 2026:
     *  "uxui ของแอพให้ดูดีที่สุด"): the Android status and navigation bars
     *  took the top and bottom of the face, under the brand and the mic.
     *  Staff still reach them -- a swipe from the edge shows them for a few
     *  seconds (transient) -- and nothing here changes focus, so the
     *  focus-loss stop in onWindowFocusChanged keeps its meaning. */
    private void hideSystemBars() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            WindowInsetsController bars = getWindow().getInsetsController();
            if (bars == null) return;
            bars.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            bars.hide(WindowInsets.Type.systemBars());
        } else {
            getWindow().getDecorView().setSystemUiVisibility(
                    View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                            | View.SYSTEM_UI_FLAG_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                            | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                            | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        }
    }

    /** Default face for customers; the operator UI stays hidden until staff reveal it. */
    private void showEmma() {
        operatorVisible = false;
        stopAndDisarm("กลับหน้า Emma", true);   // explicit: a guaranteed final REST stop
        disconnectSdk();                          // release the SDK: Emma mode is not the wheel owner
        operatorRoot.setVisibility(View.GONE);
        emmaFace.view().setVisibility(View.VISIBLE);
        emmaFace.onActivityResume();              // Emma listens again
        if (array != null) array.resume();
    }

    private void showOperator() {
        if (faceDrive) stopFaceDrive("เปิดหน้าคุม — ปิดขับด้วยจอยกับหน้า Emma");
        operatorVisible = true;
        // Review2 #24: every operator visit starts with the manual arm keys
        // locked until X, whatever a voice gesture's connect left behind.
        upperBodyArmed = false;
        updateUpperBody(upperBody != null && upperBody.isConnected()
                ? "แขน: เชื่อมอยู่ · กด X เพื่อเปิดแขน" : "แขน: ยังไม่เชื่อม", 0xFFFFC857);
        // A walk is stopped BEFORE the operator screen connects the SDK
        // (refreshBaseStatus waits for the stop): two drivers on the wheels.
        stopBodyAndNav("operator_screen", "operator_screen", false);
        emmaFace.onActivityPause();         // release the mic while staff drive -- Emma isn't listening
        if (array != null) array.pause();   // the array too (its last state stays on this screen)
        emmaFace.view().setVisibility(View.GONE);
        operatorRoot.setVisibility(View.VISIBLE);
        refreshBaseStatus();
    }

    private void toggleOperator() {
        if (operatorVisible) showEmma();
        else showOperator();
    }

    @Override
    public void onInputDeviceAdded(int deviceId) {
        scanControllers();
    }

    @Override
    public void onInputDeviceChanged(int deviceId) {
        scanControllers();
    }

    @Override
    public void onInputDeviceRemoved(int deviceId) {
        scanControllers();
        startHeld = false;   // a controller unplugged mid-hold must not latch the toggle
        stopAndDisarm("จอยหลุด — หยุดแล้ว");
    }

    private void scanControllers() {
        InputDevice found = null;
        for (int id : inputManager.getInputDeviceIds()) {
            InputDevice device = inputManager.getInputDevice(id);
            if (device == null) continue;
            int sources = device.getSources();
            if ((sources & InputDevice.SOURCE_JOYSTICK) == InputDevice.SOURCE_JOYSTICK ||
                    (sources & InputDevice.SOURCE_GAMEPAD) == InputDevice.SOURCE_GAMEPAD) {
                found = device;
                break;
            }
        }
        controllerConnected = found != null;
        final String label = found == null ? "จอย Xbox: ยังไม่พบ" : "จอย: " + found.getName();
        ui.post(() -> {
            controllerText.setText(label);
            controllerText.setTextColor(controllerConnected ? 0xFF5EE6A8 : 0xFFFFC857);
            updateArmButton();
        });
    }

    private void refreshBaseStatus() {
        io.execute(() -> {
            try {
                if (nav != null) nav.awaitStopped(NavLauncher.STOP_DRAIN_MS);
                showState("กำลังสลับจาก Aobo และเชื่อมฐานล้อ…", 0xFFFFC857);
                stopConflictingVendorApp();
                disconnectSdk();
                ensureSdkConnected();
                JSONObject power = getJson(POWER);
                baseConnected = sdkPlatform != null;
                String model = sdkPlatform.getModelName();
                publishBaseStatus(model, power);
                showState("ยังไม่เปิดควบคุม", 0xFFFFC857);
            } catch (Exception e) {
                baseConnected = false;
                ui.post(() -> {
                    baseText.setText("ฐานล้อ: ติดต่อไม่ได้");
                    baseText.setTextColor(0xFFFF5F73);
                    updateArmButton();
                });
            }
        });
    }

    /** Review #32: bounded. This runs on io inside a walk's launch
     *  (releaseBase) and a gesture's ensureArm; an unbounded waitFor on a hung
     *  su/am left an accepted walk in "preparing" for ever. A timeout throws,
     *  which is the existing launcher_failed / arm_unavailable path. */
    private void stopConflictingVendorApp() throws Exception {
        RootShell.Result result = RootShell.run("am force-stop " + VENDOR_PACKAGE, RootShell.TIMEOUT_MS);
        if (result.exit != 0) {
            throw new IllegalStateException("ปิด Aobo ไม่สำเร็จ (exit " + result.exit + ")");
        }
        Log.i(TAG, "vendor app force-stopped before exclusive SDK connection");
        // "Emma Robot", "Emma Event" and "Emma Ceremony" are one app built three
        // times (build.gradle; the ceremony became the third, owner 9 Nov 2026):
        // a backgrounded sibling still holds the arm's serial port (closed only
        // in onDestroy) and the SDK link -- so BOTH others go, whichever this is.
        // Not fatal -- either may not be installed, and a sibling that never ran
        // holds nothing.
        for (String sibling : siblingPackages()) {
            RootShell.Result stopped = RootShell.run("am force-stop " + sibling, RootShell.TIMEOUT_MS);
            if (stopped.exit != 0) Log.w(TAG, "could not stop " + sibling + " (exit " + stopped.exit + ")");
        }
    }

    /** The two apps this one is not. */
    private String[] siblingPackages() {
        if (EmmaFace.isCeremonyApp(this)) return new String[] {EmmaFace.ROBOT_PACKAGE, EmmaFace.EVENT_PACKAGE};
        if (EmmaFace.isEventApp(this)) return new String[] {EmmaFace.ROBOT_PACKAGE, EmmaFace.CEREMONY_PACKAGE};
        return new String[] {EmmaFace.EVENT_PACKAGE, EmmaFace.CEREMONY_PACKAGE};
    }

    private void publishBaseStatus(String model, JSONObject power) {
        int battery = power == null ? -1 : power.optInt("batteryPercentage", -1);
        String docking = power == null ? "" : power.optString("dockingStatus", "");
        boolean charging = power != null && power.optBoolean("isCharging", false);
        baseDocked = "on_dock".equalsIgnoreCase(docking);
        String powerState = baseDocked
                ? " · อยู่บนแท่นชาร์จ"
                : (charging ? " · กำลังชาร์จ" : "");
        String label = "ฐานล้อ: " + model
                + (battery >= 0 ? " · แบต " + battery + "%" : "")
                + powerState;
        ui.post(() -> {
            baseText.setText(label);
            baseText.setTextColor(baseConnected ? 0xFF5EE6A8 : 0xFFFF5F73);
            updateArmButton();
        });
    }

    private void updateArmButton() {
        armButton.setEnabled(controllerConnected && baseConnected);
        armButton.setAlpha(armButton.isEnabled() ? 1f : 0.45f);
    }

    @Override
    public boolean dispatchTouchEvent(MotionEvent event) {
        if (appLocked()) return super.dispatchTouchEvent(event);   // the keypad only: no corner hold behind it
        trackCornerHold(event);        // observes only, never consumes
        // any finger on the face is somebody being served: the walk back to
        // the dock waits (observes only, like the corner hold)
        if (event.getActionMasked() == MotionEvent.ACTION_DOWN && autoReturn != null) autoReturn.activity("touch");
        return super.dispatchTouchEvent(event);
    }

    /** A 3-second hold in the top-left corner reveals the operator screen. Moving
     *  out of the corner or lifting cancels it, so only a deliberate hold counts. */
    private void trackCornerHold(MotionEvent e) {
        switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                if (e.getX() < dp(90) && e.getY() < dp(90)) {
                    cornerHeld = true;
                    ui.postDelayed(cornerRevealRun, CORNER_HOLD_MS);
                }
                break;
            case MotionEvent.ACTION_MOVE:
                if (cornerHeld && (e.getX() > dp(120) || e.getY() > dp(120))) {
                    cornerHeld = false;
                    ui.removeCallbacks(cornerRevealRun);
                }
                break;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                cornerHeld = false;
                ui.removeCallbacks(cornerRevealRun);
                break;
            default:
                break;
        }
    }

    /** The pad's stop (B): the one key the staff-code keypad lets through (AppLock). */
    private static boolean isStopKey(int key) {
        return key == KeyEvent.KEYCODE_BUTTON_B;
    }

    private static boolean isGamepadButton(int key) {
        return KeyEvent.isGamepadButton(key)
                || key == KeyEvent.KEYCODE_DPAD_UP || key == KeyEvent.KEYCODE_DPAD_DOWN
                || key == KeyEvent.KEYCODE_DPAD_LEFT || key == KeyEvent.KEYCODE_DPAD_RIGHT
                || key == KeyEvent.KEYCODE_DPAD_CENTER;
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        int key = event.getKeyCode();
        boolean down = event.getAction() == KeyEvent.ACTION_DOWN;
        // Locked (AppLock): the pad opens nothing and drives nothing -- B, the stop, still stops (below)
        if (appLocked() && isGamepadButton(key) && !isStopKey(key)) return true;
        if (down && autoReturn != null) autoReturn.activity("key");   // somebody is at the robot
        // Hidden staff toggle between the Emma face and the operator screen:
        // hold START, then press SELECT. Invisible to a customer bumping the pad.
        if (key == KeyEvent.KEYCODE_BUTTON_START) {
            startHeld = down;
            if (down && event.getRepeatCount() == 0) startPressedAt = SystemClock.elapsedRealtime();
            return true;
        }
        if (key == KeyEvent.KEYCODE_BUTTON_SELECT && down && event.getRepeatCount() == 0) {
            if (startHeld) toggleOperator();
            return true;
        }
        // B always stops and locks, in either mode -- and EXPLICITLY, so the
        // chassis REST cancel fires even in Emma mode where the SDK was never
        // connected here (motion started by the vendor app / RoboStudio still stops).
        if (key == KeyEvent.KEYCODE_BUTTON_B && down && event.getRepeatCount() == 0) {
            // review #21: with a walk live, the board DELETE is NavLauncher's
            // step 4 (after SIGINT and kill); an immediate one here raced the
            // tether stop and drive_route renewed the deleted action
            boolean navLive = stopBodyAndNav(null, "stop_pressed", true);
            stopAndDisarm("ปุ่ม B — หยุดและล็อกแล้ว", true, !navLive);
            return true;
        }
        // Arm/drive keys only while the operator screen is up, so a customer's
        // stray button press can never arm the chassis or move the arm.
        if (operatorVisible) {
            if (key == KeyEvent.KEYCODE_BUTTON_A && down && event.getRepeatCount() == 0) {
                if (!screenArmed && controllerConnected && baseConnected) armControls();
                return true;
            }
            if (key == KeyEvent.KEYCODE_BUTTON_X && down && event.getRepeatCount() == 0) {
                connectUpperBody();
                return true;
            }
            if (key == KeyEvent.KEYCODE_DPAD_LEFT && down && event.getRepeatCount() == 0) {
                selectArmGroup(-1);
                return true;
            }
            if (key == KeyEvent.KEYCODE_DPAD_RIGHT && down && event.getRepeatCount() == 0) {
                selectArmGroup(1);
                return true;
            }
            if (key == KeyEvent.KEYCODE_BUTTON_Y && down && event.getRepeatCount() == 0) {
                playSelectedArmGroup();
                return true;
            }
        }
        // The gamepad drives with her face up (owner 30 Nov ~18:00, the debut by hand: "จะเชื่อมจอยแล้วบังคับเองเลย"):
        // START held + A arms it, the same again disarms -- the operator screen's own drive (A, the stick, its
        // lidar stop), without hiding the face, pausing her call or the 60 s latch that screen sets. The event-day
        // apps only (startFaceDrive); B stops and latches as ever (above).
        if (!operatorVisible && key == KeyEvent.KEYCODE_BUTTON_A && down && event.getRepeatCount() == 0
                && (startHeld || SystemClock.elapsedRealtime() - startPressedAt < START_THEN_A_MS)) {
            startPressedAt = 0L;                 // one START, one toggle
            if (faceDrive) stopFaceDrive("ปิดขับด้วยจอยแล้ว");
            else startFaceDrive();
            return true;
        }
        // In customer mode, swallow every other gamepad button so a stray press
        // cannot trigger a framework fallback (e.g. B->BACK) that backgrounds the
        // kiosk or clicks a focused control on the Emma page.
        if (!operatorVisible && isGamepadButton(key)) return true;
        return super.dispatchKeyEvent(event);
    }

    private void connectUpperBody() {
        if (upperBodyArmed && upperBody.isConnected()) {
            updateUpperBody("แขน: พร้อม · เลือกชุดท่าแล้วกด Y", 0xFF5EE6A8);
            return;
        }
        updateUpperBody("แขน: กำลังเตรียม CH340…", 0xFFFFC857);
        final int stopsAtQueue = armStops.get();
        io.execute(() -> {
            try {
                stopConflictingVendorApp();
                upperBody.connect();
                if (armStops.get() != stopsAtQueue) {
                    updateUpperBody("แขน: เชื่อมแล้ว · ล็อกอยู่ กด X เพื่อเปิด", 0xFFFFC857);
                    return;
                }
                upperBodyArmed = true;
                updateUpperBody("แขน: พร้อม · เลือกชุดท่าแล้วกด Y", 0xFF5EE6A8);
            } catch (Exception e) {
                Log.e(TAG, "arm connection failed", e);
                upperBodyArmed = false;
                updateUpperBody("แขน: เชื่อมไม่สำเร็จ — " + e.getMessage(), 0xFFFF5F73);
            }
        });
    }

    /** Called only by the trusted face page for the verified handshake group.
     *  The gates it always had stay here; the arm itself is BodyController's,
     *  so the greeting shares the one lock with voice gestures and the rest
     *  before a walk, and its rest-return is the same one they use. */
    private void requestArmGreeting() {
        if (!faceForeground || operatorVisible || !windowFocused) return;
        body.greet();
    }

    /** The operator's group owns the next #AGF: a scheduled rest-return of an
     *  earlier gesture is void (after a stop NOTHING may move on a timer). */
    private void cancelGreetingHome() {
        if (body != null) body.voidRestReturn();
    }

    private void selectArmGroup(int delta) {
        int next = selectedArmGroup + delta;
        if (next < ARM_GROUP_MIN) next = ARM_GROUP_MAX;
        if (next > ARM_GROUP_MAX) next = ARM_GROUP_MIN;
        selectedArmGroup = next;
        String evidence = next == 3 ? " · เคยยืนยันว่าทำให้แขนยก" : " · ยังไม่ระบุชื่อ";
        final String label = "ชุดท่า " + next + evidence;
        ui.post(() -> armGroupText.setText(label));
    }

    private void playSelectedArmGroup() {
        if (!upperBodyArmed || !upperBody.isConnected()) {
            updateArmCommand("กด X เพื่อเปิดแขนก่อน", 0xFFFF5F73);
            return;
        }
        cancelGreetingHome();   // the operator's group owns the next #AGF
        final int group = selectedArmGroup;
        final int stopsAtQueue = armStops.get();
        io.execute(() -> {
            if (!armCommandStillWanted(stopsAtQueue)) return;
            try {
                upperBody.playGroup(group);
                updateArmCommand("สั่งชุดท่า " + group + " หนึ่งรอบ", 0xFF80DFFF);
            } catch (Exception e) {
                upperBodyArmed = false;
                updateArmCommand("ส่งชุดท่าไม่สำเร็จ: " + e.getMessage(), 0xFFFF5F73);
            }
        });
    }

    private void selectServoChannel(int delta) {
        int next = selectedServoChannel + delta;
        if (next < SERVO_CHANNEL_MIN) next = SERVO_CHANNEL_MAX;
        if (next > SERVO_CHANNEL_MAX) next = SERVO_CHANNEL_MIN;
        selectedServoChannel = next;
        selectedServoPulse = motionDraft.targetFor(next, 1500);
        publishServoSelection();
    }

    private void changeServoPulse(int delta) {
        selectedServoPulse = Math.max(500, Math.min(2500, selectedServoPulse + delta));
        publishServoSelection();
    }

    private void publishServoSelection() {
        final String label = "ช่อง " + selectedServoChannel + " · ค่าที่จะสั่ง "
                + selectedServoPulse + " (ไม่ใช่ตำแหน่งที่วัดได้)";
        final String evidence = channelEvidence(selectedServoChannel);
        ui.post(() -> {
            servoText.setText(label);
            if (channelEvidenceText != null) channelEvidenceText.setText(evidence);
        });
        publishBodyNavStatus();
    }

    private String channelEvidence(int channel) {
        if (channel == 5) {
            return "หลักฐานช่อง 5: เคยเห็นแขนขยับ แต่ยังไม่ยืนยันด้านหรือข้อต่อ";
        }
        if (channel == 7) return "หลักฐานช่อง 7: ภาพทดสอบยืนยันการหันหัว";
        if (channel == 8) return "หลักฐานช่อง 8: ภาพทดสอบยืนยันการก้มเงยหัว";
        if (channel == 1 || channel == 2 || channel == 3 || channel == 4 || channel == 11) {
            return "ช่อง " + channel + ": เคยทดสอบแล้ว แต่ภาพเดิมยังไม่เห็นผลชัด";
        }
        return "ช่อง " + channel + ": ยังไม่ได้ทดสอบและจับคู่กับส่วนจริง";
    }

    private void sendSelectedServo() {
        if (!upperBodyArmed || !upperBody.isConnected()) {
            updateArmCommand("กด X เพื่อเปิดแขนก่อน", 0xFFFF5F73);
            return;
        }
        final int channel = selectedServoChannel;
        final int pulse = selectedServoPulse;
        final int stopsAtQueue = armStops.get();
        io.execute(() -> {
            if (!armCommandStillWanted(stopsAtQueue)) return;
            try {
                upperBody.setServo(channel, pulse, 3000);
                motionDraft.rememberTarget(channel, pulse);
                persistDraft();
                publishDraftStatus();
                updateArmCommand("สั่งช่อง " + channel + " = " + pulse + " / 3000 ms", 0xFF80DFFF);
            } catch (Exception e) {
                upperBodyArmed = false;
                updateArmCommand("ส่งช่องไม่สำเร็จ: " + e.getMessage(), 0xFFFF5F73);
            }
        });
    }

    private void resetUpperBodyHome() {
        if (!upperBodyArmed || !upperBody.isConnected()) {
            updateArmCommand("กด X เพื่อเปิดแขนก่อน", 0xFFFF5F73);
            return;
        }
        final int stopsAtQueue = armStops.get();
        io.execute(() -> {
            if (!armCommandStillWanted(stopsAtQueue)) return;
            try {
                upperBody.resetHome();
                motionDraft.clearCommandedTargets();
                selectedServoPulse = 1500;
                persistDraft();
                publishServoSelection();
                publishDraftStatus();
                updateArmCommand("ส่งกลุ่ม 99 ให้กลับท่าพักเดิมแล้ว", 0xFF5EE6A8);
            } catch (Exception e) {
                upperBodyArmed = false;
                updateArmCommand("คืนท่าพักไม่สำเร็จ: " + e.getMessage(), 0xFFFF5F73);
            }
        });
    }

    private void stepFrameMs(int delta) {
        int n = BodyGestures.STUDIO_FRAME_MS.length;
        frameMsIndex = Math.max(0, Math.min(n - 1, frameMsIndex + delta));
        publishDraftStatus();
    }

    private void captureDraftFrame() {
        try {
            motionDraft.captureFrame(BodyGestures.STUDIO_FRAME_MS[frameMsIndex]);
            persistDraft();
            publishDraftStatus();
            updateArmCommand("จำคีย์เฟรม " + motionDraft.frameCount() + " แล้ว", 0xFF5EE6A8);
        } catch (Exception e) {
            updateArmCommand(e.getMessage(), 0xFFFF5F73);
        }
    }

    private void playDraftMotion() {
        if (!upperBodyArmed || !upperBody.isConnected()) {
            updateArmCommand("กด X เพื่อเปิดแขนก่อน", 0xFFFF5F73);
            return;
        }
        try {
            // §2c rule 5: somebody watched it move -- review2 #22: ALL of it.
            // Only onDone marks it played: a stop (B, the STOP bar, a newer
            // command) ends the run without onDone, and a dead board aborts.
            final int editsAtStart = motionDraft.startPlayback();
            upperBody.playFrames(motionDraft.frames(), null,
                    () -> ui.post(() -> {
                        motionDraft.markPlayed(editsAtStart);
                        updateArmCommand("เล่นร่างท่าจบครบทุกคีย์เฟรม — บันทึกเป็นท่าได้", 0xFF5EE6A8);
                    }),
                    () -> ui.post(() -> {
                        motionDraft.playbackCut();
                        updateArmCommand("ร่างท่าเล่นไม่จบ — บอร์ดแขนหลุด (ต้องเล่นใหม่ให้จบก่อนบันทึก)", 0xFFFF5F73);
                    }));
            updateArmCommand("เริ่มเล่นร่างท่า " + motionDraft.frameCount() + " คีย์เฟรม", 0xFF80DFFF);
        } catch (Exception e) {
            updateArmCommand("เล่นร่างท่าไม่ได้: " + e.getMessage(), 0xFFFF5F73);
        }
    }

    private void clearDraftMotion() {
        if (upperBody != null) upperBody.stopAll();
        motionDraft.clear();
        selectedServoPulse = 1500;
        persistDraft();
        publishServoSelection();
        publishDraftStatus();
        updateArmCommand("ล้างร่างท่าแล้ว", 0xFFFFC857);
    }

    private void persistDraft() {
        getSharedPreferences(STUDIO_PREFS, MODE_PRIVATE).edit()
                .putString(STUDIO_DRAFT, motionDraft.toJson()).apply();
    }

    private void publishDraftStatus() {
        String lengths = motionDraft.frameLengths();
        final String label = "ร่างท่า: " + motionDraft.frameCount() + " คีย์เฟรม"
                + (lengths.isEmpty() ? "" : " (" + lengths + ")") + " · "
                + motionDraft.targetCount() + " ช่องที่เคยสั่ง";
        final String frameMs = String.format(java.util.Locale.US, "เวลาคีย์เฟรมถัดไป %.1f วิ",
                BodyGestures.STUDIO_FRAME_MS[frameMsIndex] / 1000.0);
        ui.post(() -> {
            if (poseDraftText != null) poseDraftText.setText(label);
            if (frameMsText != null) frameMsText.setText(frameMs);
        });
    }

    private void updateUpperBody(String value, int colour) {
        ui.post(() -> {
            if (upperBodyText != null) {
                upperBodyText.setText(value);
                upperBodyText.setTextColor(colour);
            }
            if (upperBodyButton != null) {
                upperBodyButton.setText(upperBodyArmed ? "แขนพร้อม (X)" : "เชื่อมและเปิดแขน (X)");
            }
        });
    }

    private void updateArmCommand(String value, int colour) {
        ui.post(() -> {
            if (armCommandText != null) {
                armCommandText.setText(value);
                armCommandText.setTextColor(colour);
            }
        });
    }

    private void armControls() {
        screenArmed = true;
        ui.post(() -> {
            armButton.setText("ปิดควบคุมฐานล้อ");
            armButton.setBackgroundColor(0xFF73551A);
        });
        showState("กำลังตรวจฐานล้อ…", 0xFFFFC857);
        io.execute(() -> {
            try {
                ensureSdkConnected();
                leaveDockIfNeeded();
                showState("พร้อม · ใช้ก้านซ้ายได้เลย", 0xFF5EE6A8);
                startPumpIfReady();
            } catch (Exception e) {
                Log.e(TAG, "navigation SDK preparation failed", e);
                String detail = e.getMessage();
                stopFromWorker(detail == null || detail.trim().isEmpty()
                        ? "เตรียมฐานล้อไม่สำเร็จ — หยุดและล็อก"
                        : "เตรียมฐานล้อไม่สำเร็จ: " + detail + " — หยุดและล็อก");
            }
        });
    }

    /** "off" / "moving" / "still": the gamepad driving with her face up. Moving = a pulse in flight or within
     *  FACE_DRIVE_STILL_MS of the last one (the stick's own gaps are not stops). */
    String faceDriveState() {
        if (!faceDrive || operatorVisible) return "off";
        boolean moving = pumping.get() || SystemClock.elapsedRealtime() - faceDriveLastPulse < FACE_DRIVE_STILL_MS;
        return moving ? "moving" : "still";
    }

    /** START held + A with her face up: the operator screen's drive (armControls), the face staying. The event-day
     *  apps only -- the sales app's gamepad is as it was. Refused while this app walks (two drivers on the wheels). */
    private void startFaceDrive() {
        if (!EmmaFace.playsPageant(this) || operatorVisible || faceDrive) return;
        String why = faceDriveRefusal();
        if (why != null) {
            faceDriveNote(why);
            return;
        }
        lastX = 0f;                                  // only a stick moved after this arming drives (review 30 Nov)
        lastY = 0f;
        faceDrive = true;
        screenArmed = false;                         // the wheels only once the base is known off the dock (below)
        faceDriveLastPulse = 0L;
        faceDriveHoldSaid = false;
        final int attempt = faceDriveAttempt.incrementAndGet();
        Log.i(TAG, "face drive: arming (START+A)");
        bodyOrNavChanged(false);
        io.execute(() -> {
            try {
                stopConflictingVendorApp();
                ensureSdkConnected();
                baseConnected = sdkPlatform != null;
                // Never off the dock by itself (review 30 Nov): the operator screen's arm undocks 15 cm forward
                // (leaveDockIfNeeded) -- with her face up that is a move nobody asked for, in the box before card 1.
                // Card 1 walks her out of the box; the gamepad takes over from there.
                JSONObject power = getRequiredJson(POWER, 3);
                if ("on_dock".equalsIgnoreCase(power.optString("dockingStatus", ""))) {
                    ui.post(() -> {
                        if (attempt == faceDriveAttempt.get()) {
                            stopFaceDrive("หุ่นยังอยู่บนแท่น — ให้การ์ด 1 พาออกจากกล่องก่อน แล้วค่อยเปิดขับ");
                        }
                    });
                    return;
                }
            } catch (Exception e) {
                Log.e(TAG, "face drive: the base could not be connected", e);
                ui.post(() -> {
                    if (attempt == faceDriveAttempt.get()) stopFaceDrive("เชื่อมฐานล้อไม่ได้ — ขับด้วยจอยไม่ได้");
                });
                return;
            }
            ui.post(() -> {
                // disarmed meanwhile, or a later attempt (START+A off and on again) owns the arming now
                if (!faceDrive || operatorVisible || attempt != faceDriveAttempt.get()) return;
                String late = faceDriveRefusal();
                if (late != null) {
                    stopFaceDrive(late);
                    return;
                }
                screenArmed = true;
                startFaceScan();
                Log.i(TAG, "face drive: armed");
                faceDriveNote("เปิดขับด้วยจอยแล้ว — ☰+A อีกครั้งเพื่อปิด, B = หยุดฉุกเฉิน");
                startPumpIfReady();
            });
        });
    }

    /** Why the gamepad may not drive with her face up now, or null: this app's own walk, a walk state it cannot read
     *  (unknown is not idle), or a hand a stop may have left out. A stop's 60 s latch does NOT refuse it: every stop
     *  ends this drive and only a person's START+A arms it again -- the operator screen's own drive never read the
     *  latch either (review 2, 30 Nov: an ack timeout's STOP would have locked the pad out for a minute on stage). */
    private String faceDriveRefusal() {
        if (!controllerConnected) return "ยังไม่พบจอย";
        String block = nav == null ? "nav_unknown" : nav.bodyBlock();
        if ("navigating".equals(block)) return "หุ่นกำลังเดินเองอยู่ — ขับด้วยจอยไม่ได้";
        if (block != null) return "ยังอ่านสถานะการเดินของหุ่นไม่ได้ — รอสักครู่แล้วกดใหม่";
        if (armMaybeOut()) return "แขนอาจค้างจากการกดหยุด — กด \"เอามือลง\" ก่อน แล้วค่อยเปิดขับ";
        return null;
    }

    /** No wheel turns with a hand out, her face up: a gesture in any phase (BodyController.moving -- its hold, its
     *  lowering), or one a stop froze where it was (`armMaybeOut`). */
    private boolean faceDriveHeld() {
        if (body == null) return false;
        if (pageantWithDrive && pageantUp()) return false;   // card 1's exception: the wave rides along (owner 30 Nov)
        return body.moving() || armMaybeOut();
    }

    /** The pageant is the gesture under way now (BodyController's own status: `active`). */
    private boolean pageantUp() {
        if (body == null) return false;
        try {
            return "pageant".equals(new JSONObject(body.status()).optString("active", ""));
        } catch (Exception e) {
            return false;
        }
    }

    /** One scan's valid points in her frame (x forward, y left: angle 0 = ahead, + = left, as nearestClearance reads it),
     *  stamped `asked`. null = no scan read. */
    private FaceScan scanFrontPoints(long asked) throws Exception {
        JSONObject scan = getJson(LASER_SCAN);
        if (scan == null) return null;
        JSONArray points = scan.optJSONArray("laser_points");
        if (points == null || points.length() == 0) return null;
        int n = points.length(), k = 0;
        double[] xs = new double[n], ys = new double[n];
        for (int i = 0; i < n; i++) {
            JSONObject pt = points.optJSONObject(i);
            if (pt == null || !pt.optBoolean("valid", false)) continue;
            double angle = normaliseAngle(pt.optDouble("angle", Double.NaN));
            double distance = pt.optDouble("distance", Double.NaN);
            if (!Double.isFinite(angle) || !Double.isFinite(distance) || distance <= 0) continue;
            xs[k] = distance * Math.cos(angle);
            ys[k] = distance * Math.sin(angle);
            k++;
        }
        return new FaceScan(xs, ys, k, asked);
    }

    /** With her face up, the scan read beside the wheels: started when the drive arms, running while it is armed. */
    private void startFaceScan() {
        if (faceScanRunning) return;
        faceScanRunning = true;
        faceScanIo.execute(() -> {
            try {
                while (faceDrive) {
                    try {
                        long asked = SystemClock.elapsedRealtime();    // its age counts from the asking
                        FaceScan got = scanFrontPoints(asked);
                        if (got != null) faceFront = got;
                    } catch (Exception e) {
                        Log.w(TAG, "face drive: a scan could not be read (the last one stands until stale)", e);
                    }
                    SystemClock.sleep(FACE_SCAN_MS);
                }
            } finally {
                faceScanRunning = false;
                faceFront = null;
            }
        });
    }


    /** The last gesture was ended by a stop (BodyController.voidEverything records it "stopped" with the arm frozen
     *  where it was -- review 2): the arm may be out until a later gesture comes to rest ("done": the staff's
     *  "เอามือลง" or any gesture's own rest-return). Unreadable = maybe out. */
    private boolean armMaybeOut() {
        if (body == null) return false;
        String last = lastBodyState();
        return armFrozen || "stopped".equals(last) || last == null;
    }

    /** The last gesture's recorded end ("done" / "stopped" / "failed" / "started"), "" = none yet, null = unreadable. */
    private String lastBodyState() {
        if (body == null) return "";
        try {
            JSONObject last = new JSONObject(body.status()).optJSONObject("last");
            return last == null ? "" : last.optString("state", "");
        } catch (Exception e) {
            return null;
        }
    }

    /** What the gamepad's drive with her face up says to whoever holds the pad: the operator screen's line AND a
     *  short toast over the face (that screen is hidden in this mode -- review 30 Nov). */
    private void faceDriveNote(String text) {
        showState(text, 0xFFFFC857);
        ui.post(() -> Toast.makeText(this, text, Toast.LENGTH_SHORT).show());
    }

    /** START held + A again (or any stop): the wheels stop, the SDK is let go (her face is not the wheel owner).
     *  No latch: nothing went wrong -- B is the stop that latches. */
    private void stopFaceDrive(String reason) {
        stopFaceDrive(reason, true);
    }

    /** `endMotion` false = the loop ended because the base is someone else's now (taken, this app's walk) or it already
     *  sent its own DELETE (a failed link): no DELETE here (review round 2 -- it would end that other action). */
    private void stopFaceDrive(String reason, boolean endMotion) {
        boolean was = faceDrive;
        // moving until a moment ago: the base's action is ended here too (review 30 Nov: an automatic stop otherwise left
        // only the loop's own zero -- and the board's watchdog -- the body-and-nav stop's cancel finding no SDK)
        final boolean wasMoving = endMotion && was
                && SystemClock.elapsedRealtime() - faceDriveLastSent < FACE_DRIVE_STILL_MS;
        faceDrive = false;
        lastX = 0f;
        lastY = 0f;
        screenArmed = false;
        generation.incrementAndGet();
        direction = DIR_NONE;
        showState(reason, 0xFFFFC857);
        if (!io.isShutdown()) {
            io.execute(() -> {
                cancelSdkMove();
                if (wasMoving) {
                    try {
                        request("DELETE", CURRENT_ACTION, null);
                    } catch (Exception ignored) {
                        // the loop's zero and the board's watchdog stop her
                    }
                }
                if (!operatorVisible) {
                    disconnectSdk();
                    baseConnected = false;
                }
            });
        }
        if (was) {
            Log.i(TAG, "face drive: off (" + reason + ")");
            ui.post(() -> Toast.makeText(this, reason, Toast.LENGTH_SHORT).show());
            bodyOrNavChanged(false);
        }
    }

    private void ensureSdkConnected() {
        if (sdkPlatform != null) return;
        sdkPlatform = SlamwareCorePlatform.connect(SDK_HOST, SDK_PORT);
        Log.i(TAG, "Navigation SDK connected on port " + SDK_PORT);
    }

    private void leaveDockIfNeeded() throws Exception {
        JSONObject before = getRequiredJson(POWER, 3);
        baseDocked = "on_dock".equalsIgnoreCase(before.optString("dockingStatus", ""));
        if (!baseDocked) return;
        double requiredClearance = UNDOCK_METRES + UNDOCK_STOP_MARGIN_METRES;
        double frontClearance = nearestClearance(DIR_FORWARD);
        if (!Double.isFinite(frontClearance) || frontClearance < requiredClearance) {
            throw new IllegalStateException(String.format(Locale.US,
                    "ด้านหน้าว่าง %.2f ม. ต้องการอย่างน้อย %.2f ม.",
                    frontClearance, requiredClearance));
        }

        showState("กำลังขยับออกจากแท่น 15 ซม.…", 0xFFFFC857);
        Pose beforePose = sdkPlatform.getPose();
        if (beforePose == null) {
            throw new IllegalStateException("อ่านตำแหน่งฐานล้อไม่ได้");
        }
        long deadline = SystemClock.elapsedRealtime() + UNDOCK_TIMEOUT_MS;
        float moved = 0f;
        boolean releaseDistanceReached = false;
        int pulseCount = 0;
        while (screenArmed && SystemClock.elapsedRealtime() < deadline) {
            IMoveAction action = sdkPlatform.moveBy(MoveDirection.FORWARD);
            if (action == null || action.isEmpty()) {
                throw new IllegalStateException("ฐานล้อไม่สร้างงานออกจากแท่น");
            }
            sdkMove = action;
            pulseCount++;
            ActionStatus status = action.getStatus();
            if (pulseCount == 1 || pulseCount % 5 == 0) {
                Log.i(TAG, String.format(Locale.US,
                        "remote undock pulse=%d action=%d status=%s from=(%.3f,%.3f,%.3f) clearance=%.3f",
                        pulseCount, action.getActionId(), status, beforePose.getX(), beforePose.getY(),
                        beforePose.getYaw(), frontClearance));
            }
            SystemClock.sleep(120L);
            Pose currentPose = sdkPlatform.getPose();
            moved = currentPose == null ? 0f
                    : beforePose.getLocation().distanceTo(currentPose.getLocation());
            if (moved >= UNDOCK_METRES) {
                releaseDistanceReached = true;
                cancelSdkMove();
                Log.i(TAG, String.format(Locale.US,
                        "remote undock cancelled at measured distance %.3fm after %d pulses",
                        moved, pulseCount));
                break;
            }
            if (status == ActionStatus.ERROR) {
                throw new IllegalStateException("ออกจากแท่นไม่สำเร็จ: " + status
                        + " " + action.getReason());
            }
        }
        if (!screenArmed) {
            cancelSdkMove();
            throw new IllegalStateException("ผู้ใช้ยกเลิกการออกจากแท่น");
        }
        if (!releaseDistanceReached) {
            Pose timeoutPose = sdkPlatform.getPose();
            float timeoutMoved = timeoutPose == null ? 0f
                    : beforePose.getLocation().distanceTo(timeoutPose.getLocation());
            Log.w(TAG, String.format(Locale.US,
                    "remote undock timeout pulses=%d moved=%.3fm", pulseCount, timeoutMoved));
            cancelSdkMove();
            throw new IllegalStateException(String.format(Locale.US,
                    "ออกจากแท่นเกิน 6 วินาที (ขยับ %.2f ม.)", timeoutMoved));
        }
        sdkMove = null;
        Pose afterPose = sdkPlatform.getPose();
        moved = afterPose == null ? moved
                : beforePose.getLocation().distanceTo(afterPose.getLocation());
        long statusDeadline = SystemClock.elapsedRealtime() + 2000L;
        JSONObject verifiedPower;
        do {
            SystemClock.sleep(200L);
            verifiedPower = getRequiredJson(POWER, 3);
            baseDocked = "on_dock".equalsIgnoreCase(
                    verifiedPower.optString("dockingStatus", ""));
        } while (baseDocked && SystemClock.elapsedRealtime() < statusDeadline);
        Log.i(TAG, String.format(Locale.US,
                "undock verification moved=%.3fm dockingStatus=%s", moved,
                baseDocked ? "on_dock" : "off_dock"));
        if (moved < 0.08f) {
            throw new IllegalStateException(String.format(Locale.US,
                    "ฐานล้อขยับเพียง %.2f ม.", moved));
        }
        if (baseDocked) throw new IllegalStateException("ฐานล้อยังรายงานว่าอยู่บนแท่น");
        publishBaseStatus(sdkPlatform.getModelName(), verifiedPower);
        Log.i(TAG, "bounded SDK remote undock finished at " + moved + "m");
    }

    @Override
    public boolean dispatchGenericMotionEvent(MotionEvent event) {
        if (appLocked()) return true;             // no stick drive behind the keypad (AppLock)
        int source = event.getSource();
        boolean joystick = (source & InputDevice.SOURCE_JOYSTICK) == InputDevice.SOURCE_JOYSTICK;
        if (joystick && event.getAction() == MotionEvent.ACTION_MOVE) {
            InputDevice device = event.getDevice();
            lastX = centredAxis(event, device, MotionEvent.AXIS_X);
            lastY = centredAxis(event, device, MotionEvent.AXIS_Y);
            if (faceDrive) {
                // with her face up the arrows drive too (owner 30 Nov, the pad test: the arrows were pressed): the
                // hat's -1/0/1 in the stick's own sense (up = -Y), the arrows winning while held
                float hx = event.getAxisValue(MotionEvent.AXIS_HAT_X), hy = event.getAxisValue(MotionEvent.AXIS_HAT_Y);
                if (Math.abs(hx) > 0.5f || Math.abs(hy) > 0.5f) {
                    lastX = hx;
                    lastY = hy;
                }
                // the velocity loop reads the stick every tick (faceVelocityLoop): no direction, no pulse, no stop
                // here -- the stick back to centre is a speed easing to zero, not stopMotion's DELETE of the base
                if (autoReturn != null && (lastX != 0f || lastY != 0f)) autoReturn.activity("stick");
                startFaceVelocity();
                final float fx = lastX, fy = lastY;
                ui.post(() -> axesText.setText(String.format(Locale.US, "ก้านซ้าย  X %.2f  Y %.2f", fx, fy)));
                return true;
            }
            int next = directionFromAxes(lastX, lastY);
            if (next != direction) {
                generation.incrementAndGet();
                direction = next;
                Log.i(TAG, "gamepad direction=" + directionLabel(next));
                if (next == DIR_NONE) stopMotion("ก้านอยู่กลาง — หยุด");
                else startPumpIfReady();
            }
            final float x = lastX, y = lastY;
            ui.post(() -> axesText.setText(String.format(Locale.US,
                    "ก้านซ้าย  X %.2f  Y %.2f", x, y)));
            return true;
        }
        return super.dispatchGenericMotionEvent(event);
    }

    private float centredAxis(MotionEvent event, InputDevice device, int axis) {
        if (device == null) return 0f;
        InputDevice.MotionRange range = device.getMotionRange(axis, event.getSource());
        float value = event.getAxisValue(axis);
        float flat = range == null ? 0f : range.getFlat();
        return Math.abs(value) > Math.max(flat, STICK_DEAD_ZONE) ? value : 0f;
    }

    private int directionFromAxes(float x, float y) {
        if (Math.abs(x) < STICK_DEAD_ZONE && Math.abs(y) < STICK_DEAD_ZONE) return DIR_NONE;
        if (Math.abs(x) >= Math.abs(y)) return x > 0 ? DIR_RIGHT : DIR_LEFT;
        return y > 0 ? DIR_BACKWARD : DIR_FORWARD;
    }

    private void startPumpIfReady() {
        if (faceDrive) {
            // her face up: the velocity loop, never moveBy's pulses (one direction at a time = a stop before every
            // curve, owner 30 Nov 21:10)
            startFaceVelocity();
            return;
        }
        if (!screenArmed || !controllerConnected || !baseConnected ||
                direction == DIR_NONE || pumping.get()) return;
        final int run = generation.incrementAndGet();
        if (!pumping.compareAndSet(false, true)) return;
        io.execute(() -> driveLoop(run));
    }

    /** The velocity loop for this arming, if none runs (one at a time; a loop of an earlier arming that is still on its
     *  way out hands over in its finally). */
    private void startFaceVelocity() {
        if (!faceDrive || !screenArmed || operatorVisible || faceVelIo.isShutdown()) return;
        if (!faceVelRunning.compareAndSet(false, true)) return;
        final int attempt = faceDriveAttempt.get();
        try {
            faceVelIo.execute(() -> faceVelocityLoop(attempt));
        } catch (java.util.concurrent.RejectedExecutionException e) {
            faceVelRunning.set(false);           // the app is going away
        }
    }

    private boolean faceVelocityLive(int attempt) {
        return faceDrive && screenArmed && controllerConnected && !operatorVisible
                && attempt == faceDriveAttempt.get() && !appWalking();
    }

    /** This app's own walk is live (NavLauncher -- AutoReturn, a page tap): never two drivers. */
    private boolean appWalking() {
        return nav != null && "navigating".equals(nav.bodyBlock());
    }

    /** The last fresh scan (faceScanIo), null = none or older than FACE_SCAN_STALE_MS (= not clear). */
    private FaceScan faceFrontScan() {
        FaceScan front = faceFront;
        if (front == null || SystemClock.elapsedRealtime() - front.at > FACE_SCAN_STALE_MS) return null;
        return front;
    }

    /**
     * The gamepad's drive with her face up, every FACE_VEL_TICK_MS while it is armed: what the stick asks (FaceDriveMath:
     * forward, or slowly backward -- blind there, the one with the pad looks -- a turn with it, eased in and out), held at
     * zero while a hand is out (faceDriveHeld -- the
     * pageant's exception inside it), forward held under what the lidar ahead allows (at once, not eased) -- and sent as one
     * velocity command (BoardVelocity). Nothing asked and nothing moving = nothing sent: the board's watchdog lets the
     * action go, and the next push takes one up again from standstill.
     * Ends with the drive (every stop path sets faceDrive false; B's DELETE ends the board's action too). A person taking
     * the base (the board answers operation_fail: B on another app, the robot's own screen) ends the drive -- never taken
     * back. The link failing ends it with a DELETE: the base stops now, not at the watchdog.
     */
    private void faceVelocityLoop(int attempt) {
        BoardVelocity link = new BoardVelocity(SDK_HOST, SDK_PORT, FACE_VEL_TIMEOUT_MS, SystemClock::elapsedRealtime,
                () -> {
                    // another driver's action (a card's walk, the phone's pad): ended, as moveBy's takeover always did --
                    // its driver hears operation_fail and stops (board_walk's "taken"); never shared
                    Log.i(TAG, "face drive: taking the base over from another action");
                    try {
                        request("DELETE", CURRENT_ACTION, null);
                    } catch (Exception e) {
                        throw new java.io.IOException("could not end the base's current action", e);
                    }
                });
        // a stop while the link still takes the base over (its wait can be seconds): nothing of ours goes out
        link.wantedWhile(() -> faceVelocityLive(attempt));
        double vx = 0.0, w = 0.0;                 // what was last sent
        long last = SystemClock.elapsedRealtime();
        boolean taken = false, moving = false;
        int sends = 0;
        Log.i(TAG, "face drive: velocity loop on");
        try {
            while (faceVelocityLive(attempt)) {
                long now = SystemClock.elapsedRealtime();
                double dt = Math.min(0.3, Math.max(0.0, (now - last) / 1000.0));
                last = now;
                double[] want = FaceDriveMath.target(lastX, lastY, STICK_DEAD_ZONE);
                boolean asked = want[0] != 0.0 || want[1] != 0.0;
                if (faceDriveHeld()) {
                    if (asked && !faceDriveHoldSaid) {
                        faceDriveHoldSaid = true;
                        faceDriveNote(armMaybeOut() ? "แขนอาจค้างจากการกดหยุด — กด \"เอามือลง\" ก่อนขับ"
                                                    : "แขนยังยกอยู่ — รอแขนลงก่อนขับ");
                    }
                    want[0] = 0.0;
                    want[1] = 0.0;
                } else {
                    faceDriveHoldSaid = false;
                }
                // the room ahead in her strip bent along the curve she is on (the last command), and the scan's own
                // age added to the braking budget (review round 2) -- no fresh scan = nothing forward
                FaceScan scan = faceFrontScan();
                double front = scan == null ? Double.NaN
                        : FaceDriveMath.frontFree(scan.xs, scan.ys, scan.n, FaceDriveMath.kappa(vx, w));
                double age = scan == null ? 0.0 : (now - scan.at) / 1000.0;
                double[] next = FaceDriveMath.step(vx, w, want[0], want[1], FaceDriveMath.forwardCap(front, age), dt);
                if (next[0] == 0.0 && next[1] == 0.0 && vx == 0.0 && w == 0.0) {
                    // standing and nothing asked: no send (the last one was a zero)
                    if (moving) {
                        moving = false;
                        Log.i(TAG, "face drive: still");
                        ui.postDelayed(() -> bodyOrNavChanged(false), FACE_DRIVE_STILL_MS + 100L);
                    }
                    SystemClock.sleep(FACE_VEL_TICK_MS);
                    continue;
                }
                faceDriveLastPulse = now;
                if (!moving) {
                    moving = true;
                    bodyOrNavChanged(false);      // "moving" reaches the server before the wheels do
                }
                if (!faceVelocityLive(attempt)) break;
                BoardVelocity.Sent sent = link.set(next[0], next[1]);
                if (sent != BoardVelocity.Sent.TAKEN) faceDriveLastSent = SystemClock.elapsedRealtime();
                if (sent == BoardVelocity.Sent.TAKEN) {
                    taken = true;
                    Log.i(TAG, "face drive: the board's velocity action was taken (B / the robot's screen)");
                    ui.post(() -> {
                        if (faceDrive && attempt == faceDriveAttempt.get()) {
                            stopFaceDrive("ฐานล้อถูกหยุดจากที่อื่น — กด ☰+A เพื่อขับใหม่", false);
                        }
                    });
                    break;
                }
                if (sent == BoardVelocity.Sent.RENEWED) {
                    vx = 0.0;                     // the wheels stood still: ease up from zero
                    w = 0.0;
                } else {
                    vx = next[0];
                    w = next[1];
                }
                sends++;
                if (sends == 1 || sends % 10 == 0) {
                    Log.i(TAG, String.format(Locale.US, "face drive: send=%d vx=%.2f w=%.2f front=%.2f age=%.2f",
                            sends, vx, w, front, age));
                }
                SystemClock.sleep(FACE_VEL_TICK_MS);
            }
        } catch (BoardVelocity.StoppedException e) {
            // stopped during the takeover's wait: nothing of ours was sent; the stop path does the rest
            Log.i(TAG, "face drive: stopped while taking the base over");
        } catch (Exception e) {
            Log.e(TAG, "face drive: velocity control failed", e);
            final boolean busy = e instanceof BoardVelocity.BaseBusyException;
            try {
                request("DELETE", CURRENT_ACTION, null);   // stop now, not at the board's watchdog
            } catch (Exception ignored) {
                // the board's watchdog stops the wheels ~1 s after the last send
            }
            ui.post(() -> {
                if (faceDrive && attempt == faceDriveAttempt.get()) {
                    stopFaceDrive(busy ? "หุ่นยังมีการเดินอื่นค้างอยู่ — ยังขับแทนไม่ได้ กด ☰+A อีกครั้ง"
                                       : "ติดต่อฐานล้อขัดข้อง — หยุดแล้ว กด ☰+A เพื่อขับใหม่", false);
                }
            });
        } finally {
            if (faceDrive && attempt == faceDriveAttempt.get() && appWalking()) {
                ui.post(() -> {
                    if (faceDrive && attempt == faceDriveAttempt.get()) {
                        // (no DELETE: the action now current is this app's own walk -- review round 2)
                        stopFaceDrive("หุ่นเริ่มเดินเอง — ปิดขับด้วยจอยแล้ว", false);
                    }
                });
            }
            link.stop(taken);                     // a zero (unless a person took the base) and the socket closed
            faceVelRunning.set(false);
            Log.i(TAG, "face drive: velocity loop off");
            if (moving) ui.postDelayed(() -> bodyOrNavChanged(false), FACE_DRIVE_STILL_MS + 100L);
            ui.post(this::startFaceVelocity);    // a later arming that found this loop still running starts its own
        }
    }

    private void driveLoop(int run) {
        try {
            int commandDirection = direction;
            int pulseCount = 0;
            while (run == generation.get() && screenArmed && controllerConnected &&
                    direction == commandDirection && !faceDrive) {
                // the operator screen's drive only: with her face up it is the velocity loop (faceVelocityLoop)
                if (!safeToMove(commandDirection)) {
                    stopFromWorker("มีสิ่งกีดขวางหรืออ่านลิดาร์ไม่ได้ — หยุดและล็อก");
                    return;
                }
                if (run != generation.get()) return;
                pulseSdkMove(commandDirection);
                pulseCount++;
                if (pulseCount == 1 || pulseCount % 10 == 0) {
                    Log.i(TAG, "SDK MoveBy pulse=" + pulseCount
                            + " direction=" + directionLabel(commandDirection));
                }
                if (pulseCount == 1) {
                    showState("กำลัง" + directionLabel(commandDirection), 0xFF5EE6A8);
                }
                SystemClock.sleep(120L);
            }
        } catch (Exception e) {
            Log.e(TAG, "Navigation SDK move failed", e);
            stopFromWorker("ติดต่อฐานล้อขัดข้อง — หยุดและล็อก");
        } finally {
            cancelCurrent();
            pumping.set(false);
            if (screenArmed && controllerConnected && direction != DIR_NONE) {
                startPumpIfReady();
            }
        }
    }

    private boolean safeToMove(int commandDirection) {
        if (commandDirection == DIR_LEFT || commandDirection == DIR_RIGHT) return true;
        try {
            return nearestClearance(commandDirection) >= CLEARANCE_METRES;
        } catch (Exception e) {
            return false;
        }
    }

    private double nearestClearance(int commandDirection) throws Exception {
        JSONObject scan = getJson(LASER_SCAN);
        if (scan == null) return Double.NaN;
        JSONArray points = scan.optJSONArray("laser_points");
        if (points == null || points.length() == 0) return Double.NaN;
        double nearest = Double.POSITIVE_INFINITY;
        for (int i = 0; i < points.length(); i++) {
            JSONObject p = points.optJSONObject(i);
            if (p == null || !p.optBoolean("valid", false)) continue;
            double angle = normaliseAngle(p.optDouble("angle", Double.NaN));
            double distance = p.optDouble("distance", Double.NaN);
            if (!Double.isFinite(angle) || !Double.isFinite(distance) || distance <= 0) continue;
            boolean inArc = commandDirection == DIR_FORWARD
                    ? Math.abs(angle) <= ARC_RADIANS
                    : Math.abs(Math.abs(angle) - Math.PI) <= ARC_RADIANS;
            if (inArc) nearest = Math.min(nearest, distance);
        }
        return Double.isFinite(nearest) ? nearest : Double.NaN;
    }

    private JSONObject getRequiredJson(String path, int attempts) throws Exception {
        for (int attempt = 1; attempt <= attempts; attempt++) {
            JSONObject value = getJson(path);
            if (value != null) return value;
            if (attempt < attempts) SystemClock.sleep(100L);
        }
        throw new IllegalStateException("อ่านสถานะฐานล้อไม่ได้");
    }

    private double normaliseAngle(double angle) {
        while (angle > Math.PI) angle -= Math.PI * 2.0;
        while (angle < -Math.PI) angle += Math.PI * 2.0;
        return angle;
    }

    private void pulseSdkMove(int commandDirection) {
        MoveDirection sdkDirection;
        switch (commandDirection) {
            case DIR_FORWARD: sdkDirection = MoveDirection.FORWARD; break;
            case DIR_BACKWARD: sdkDirection = MoveDirection.BACKWARD; break;
            case DIR_RIGHT: sdkDirection = MoveDirection.TURN_RIGHT; break;
            case DIR_LEFT: sdkDirection = MoveDirection.TURN_LEFT; break;
            default: throw new IllegalArgumentException("direction " + commandDirection);
        }
        sdkMove = sdkPlatform.moveBy(sdkDirection);
        if (sdkMove == null || sdkMove.isEmpty()) {
            throw new IllegalStateException("Navigation SDK returned an empty MoveBy action");
        }
    }

    private void stopMotion(String reason) {
        generation.incrementAndGet();
        direction = DIR_NONE;
        showState(reason, 0xFFFFC857);
        io.execute(this::cancelCurrent);
    }

    private void stopAndDisarm(String reason) {
        stopAndDisarm(reason, false);
    }

    private void stopAndDisarm(String reason, boolean explicit) {
        stopAndDisarm(reason, explicit, true);
    }

    /** deleteNow=false when a live walk's stop escalation will DELETE the
     *  board action itself, last (§4, review #21): a DELETE while drive_route
     *  lives reads as a link drop and its VelocitySession renews the action
     *  before the launcher's next 0.2 s tick sees the stop. The SDK move this
     *  app may own is still cancelled at once. */
    /** On `io`, just before an operator arm command touches the arm. */
    private boolean armCommandStillWanted(int stopsAtQueue) {
        if (upperBodyArmed && armStops.get() == stopsAtQueue) return true;
        updateArmCommand("ยกเลิกคำสั่งแขนที่รออยู่ — กดหยุดไปแล้ว", 0xFFFFC857);
        return false;
    }

    private void stopAndDisarm(String reason, boolean explicit, boolean deleteNow) {
        armStops.incrementAndGet();
        boolean wasFaceDrive = faceDrive;
        faceDrive = false;                       // every stop path ends the gamepad's drive with her face up too
        lastX = 0f;                              // (and no stick value outlives it -- review 30 Nov)
        lastY = 0f;
        final boolean dropSdk = wasFaceDrive && !operatorVisible;   // her face is not the wheel owner
        if (wasFaceDrive) bodyOrNavChanged(false);
        screenArmed = false;
        upperBodyArmed = false;
        generation.incrementAndGet();
        direction = DIR_NONE;
        // the arm stops and nothing scheduled may move it later; the latch is
        // stopBodyAndNav's, on the paths that are a body stop
        if (body != null) body.halt();
        else if (upperBody != null) upperBody.stopAll();
        ui.post(() -> {
            if (armButton != null) {
                armButton.setText("เปิดควบคุมฐานล้อ");
                armButton.setBackgroundColor(0xFF167A58);
            }
            if (upperBodyButton != null) upperBodyButton.setText("เชื่อมและเปิดแขน (X)");
            if (upperBodyText != null && upperBody != null && upperBody.isConnected()) {
                upperBodyText.setText("แขน: เชื่อมแล้ว · ล็อกอยู่ กด X เพื่อเปิด");
                upperBodyText.setTextColor(0xFFFFC857);
            }
        });
        showState(reason, 0xFFFFC857);
        if (!io.isShutdown()) {
            io.execute(() -> {
                if (deleteNow) cancelCurrent(explicit);
                else cancelSdkMove();
                if (dropSdk) {                   // (after the cancel: a DELETE needs the SDK it was sent through)
                    disconnectSdk();
                    baseConnected = false;
                }
            });
        }
    }

    private void stopFromWorker(String reason) {
        lastX = 0f;
        lastY = 0f;
        if (faceDrive) {
            // an obstacle or a lost base with her face up: the drive ends (START+A arms it again)
            faceDrive = false;
            bodyOrNavChanged(false);
            final String said = reason;
            ui.post(() -> Toast.makeText(this, said, Toast.LENGTH_LONG).show());
            if (!io.isShutdown()) {
                io.execute(() -> {
                    cancelSdkMove();
                    disconnectSdk();
                    baseConnected = false;
                });
            }
        }
        screenArmed = false;
        generation.incrementAndGet();
        direction = DIR_NONE;
        showState(reason, 0xFFFF5F73);
        ui.post(() -> {
            armButton.setText("เปิดควบคุมฐานล้อ");
            armButton.setBackgroundColor(0xFF167A58);
        });
    }

    private void cancelCurrent() {
        cancelCurrent(false);
    }

    private void cancelCurrent(boolean explicit) {
        cancelSdkMove();
        // A DELETE to the chassis's current-action endpoint stops motion started
        // ANYWHERE -- this app's SDK path, the vendor app, or RoboStudio. On an
        // EXPLICIT stop (the B button, the STOP button) always send it, so "B
        // stops in every mode" holds even in Emma mode where this app never
        // connected the SDK. On an AUTOMATIC stop (focus loss, stick centre) only
        // send it when this app is the wheel owner (sdkPlatform set), so a routine
        // focus change in Emma mode does not keep poking a chassis it isn't driving.
        if (!explicit && sdkPlatform == null) return;
        try {
            request("DELETE", CURRENT_ACTION, null);
        } catch (Exception ignored) {
            // Best-effort second stop path; the SDK cancel above is primary.
        }
    }

    private void cancelSdkMove() {
        IMoveAction move = sdkMove;
        sdkMove = null;
        if (move == null) return;
        try {
            move.cancel();
        } catch (Exception e) {
            Log.w(TAG, "Navigation SDK action cancel failed", e);
        }
    }

    private void disconnectSdk() {
        SlamwareCorePlatform platform = sdkPlatform;
        sdkPlatform = null;
        if (platform == null) return;
        try {
            platform.disconnect();
        } catch (Exception e) {
            Log.w(TAG, "Navigation SDK disconnect failed", e);
        }
    }

    private JSONObject getJson(String path) throws Exception {
        String body = request("GET", path, null);
        return body == null || body.isEmpty() ? null : new JSONObject(body);
    }

    private String request(String method, String path, String body) throws Exception {
        HttpURLConnection connection = (HttpURLConnection) new URL(BASE_URL + path).openConnection();
        connection.setConnectTimeout(HTTP_TIMEOUT_MS);
        connection.setReadTimeout(HTTP_TIMEOUT_MS);
        connection.setRequestMethod(method);
        connection.setRequestProperty("Accept", "application/json");
        connection.setRequestProperty("Connection", "close");
        if (body != null) {
            byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            connection.setFixedLengthStreamingMode(bytes.length);
            try (OutputStream out = connection.getOutputStream()) {
                out.write(bytes);
            }
        }
        int code = connection.getResponseCode();
        InputStream stream = code >= 200 && code < 300
                ? connection.getInputStream() : connection.getErrorStream();
        StringBuilder result = new StringBuilder();
        if (stream != null) {
            try (BufferedReader reader = new BufferedReader(
                    new InputStreamReader(stream, StandardCharsets.UTF_8))) {
                String line;
                while ((line = reader.readLine()) != null) result.append(line);
            }
        }
        connection.disconnect();
        if (code < 200 || code >= 300) {
            throw new IllegalStateException("HTTP " + code + " " + result);
        }
        return result.toString();
    }

    private String directionLabel(int value) {
        switch (value) {
            case DIR_FORWARD: return "เดินหน้า";
            case DIR_BACKWARD: return "ถอยหลัง";
            case DIR_LEFT: return "หมุนซ้าย";
            case DIR_RIGHT: return "หมุนขวา";
            default: return "หยุด";
        }
    }

    private void showState(String value, int colour) {
        ui.post(() -> {
            if (stateText != null) {
                stateText.setText(value);
                stateText.setTextColor(colour);
            }
        });
    }
}

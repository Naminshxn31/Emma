package com.emma.robot.control;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Locale;

/**
 * The staff code in front of the whole app (owner 7 Dec 2026: "ตั้งรหัสทุกครั้งที่เข้าแอพ กันคนมาใช้เอง ต้องให้พนักงาน
 * ยืนคุม"; asked where, chose "ล็อกทั้งแอป": every time the app opens -- after a reboot too -- staff type the code before
 * Emma listens or talks; nobody types it = the robot talks to nobody).
 *
 * Pure: no Android here (MainActivity draws the keypad and decides what waits behind it). The code itself is never in
 * the source or the repo -- only its SHA-256, which the build makes from the Gradle property `emmaUnlockPin`
 * (resource `unlock_pin_sha256`, app/build.gradle). An APK built without it has no lock, and says so in the build log.
 * Six digits behind a hash stop a passer-by at the screen, not somebody holding the APK and adb (who has the robot
 * anyway).
 */
final class AppLock {
    /** Wrong codes in a row before the keypad waits. */
    static final int MAX_TRIES = 5;
    /** ...and how long it waits then: 10^6 codes at 5 per 30 s is a month of standing at the robot. */
    static final long WAIT_MS = 30_000L;
    /** The most digits the keypad takes. */
    static final int MAX_DIGITS = 12;

    static final String OK = "ok";
    static final String WRONG = "wrong";
    static final String WAIT = "wait";

    private final String pinSha256;
    private boolean locked;
    private int wrong;
    private long waitUntil;

    AppLock(String pinSha256) {
        String hex = pinSha256 == null ? "" : pinSha256.trim().toLowerCase(Locale.ROOT);
        this.pinSha256 = hex.matches("[0-9a-f]{64}") ? hex : "";
        this.locked = enabled();
    }

    /** A code was built in: the app opens locked. */
    boolean enabled() {
        return !pinSha256.isEmpty();
    }

    boolean locked() {
        return enabled() && locked;
    }

    /** The app left the front (home, another app, the screen off): the next time it is in front it asks again. */
    void lock() {
        if (enabled()) locked = true;
    }

    /** Milliseconds the keypad still waits after MAX_TRIES wrong codes; 0 = it takes a code. */
    long waitLeftMs(long now) {
        return Math.max(0L, waitUntil - now);
    }

    /** OK (unlocked), WRONG, or WAIT (too many wrong codes: nothing is checked until `waitLeftMs` is 0). */
    String tryPin(String pin, long now) {
        if (!enabled()) {
            locked = false;
            return OK;
        }
        if (waitLeftMs(now) > 0) return WAIT;
        if (pin != null && MessageDigest.isEqual(sha256(pin).getBytes(StandardCharsets.US_ASCII),
                pinSha256.getBytes(StandardCharsets.US_ASCII))) {
            locked = false;
            wrong = 0;
            waitUntil = 0L;
            return OK;
        }
        wrong++;
        if (wrong >= MAX_TRIES) {
            wrong = 0;
            waitUntil = now + WAIT_MS;
            return WAIT;
        }
        return WRONG;
    }

    static String sha256(String text) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8));
            StringBuilder out = new StringBuilder(64);
            for (byte b : digest) out.append(String.format(Locale.ROOT, "%02x", b));
            return out.toString();
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);      // every Android has SHA-256
        }
    }
}

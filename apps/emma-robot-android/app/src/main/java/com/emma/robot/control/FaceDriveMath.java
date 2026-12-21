package com.emma.robot.control;

/**
 * The gamepad's drive with her face up, as numbers (owner 30 Nov 21:10, after the first drive: "เวลาโค้งเหมือนจะต้องหยุดก่อน
 * ค่อยโค้งดูไม่สมูทเลย"). The vendor SDK's moveBy sends ONE direction at a time -- forward, or a turn on the spot -- so a curve
 * was forward, stop, turn, stop, forward. The board's velocity control takes a forward speed and a turn rate together
 * (BoardVelocity); this is what the stick asks of it: a speed, a turn, eased in and out, held under what the lidar ahead
 * allows. Pure -- no Android, no board -- so it is tested by running it (tests/test_face_drive_velocity.py).
 *
 * Every figure is one the robot has already run, or under it:
 * - VMAX 0.40 m/s: the board's own top is 0.50 (base.max_moving_speed, scripts/board_walk.py BOARD_TOP_SPEED); card 1's
 *   walks hold lines at up to 0.40 (FORWARD_HOLD_LINE_SPEED_MAX).
 * - ACCEL 0.45 m/s^2: board_walk's GLIDE_ACCEL, measured on the robot's own lanes (no more asked there: an arm by a corner).
 * - DECEL 0.80: letting go of the stick should stop her soon; the board brakes at its own rate (median 0.56 measured)
 *   -- asking more only means "as fast as the board brakes".
 * - turns: W_SPOT 0.80 rad/s on the spot (46 deg/s), easing to W_AT_VMAX 0.50 at full speed (a 0.8 m radius) -- a curve
 *   at speed is gentle, a turn standing still is quick.
 * - the lidar ahead, as app/robot_lanes.py `front_distance` reads it for every card walk: the lidar is at her turning
 *   centre, her front face FACE_M 0.30 ahead of it (ROBOT_BASE_LENGTH / 2); what counts is the strip her body with its
 *   arms sweeps going straight on -- HALF_STRIP 0.44 a side (ROBOT_HALF_WIDTH 0.39 + 0.05) -- past the front face, the
 *   MIN_PTS-th nearest return (one is dust on the window, three a chair leg) within RANGE_M. (Review 30 Nov: the first
 *   draft took the pulses' ±35 deg cone from the lidar -- its stop at 0.25 from the LIDAR is inside her body, and the cone
 *   misses a leg 0.3 m to the side half a metre ahead.) On a curve the strip WIDENS into the turn (review round 2: a
 *   straight strip lets the inner edge of a 0.8 m-radius curve leave it by ~0.16 m half a metre ahead): a point counts
 *   when it is in the straight strip OR in the strip bent along the arc, y - kappa x^2 / 2 (kappa = omega / vx) -- the
 *   union, never the bent one alone (review round 3: moving the whole strip inward dropped what her OUTER front corner
 *   sweeps on the curve, a point dead ahead 0.9 m out at full speed and turn). Forward is held to the speed that still stops
 *   STOP_FREE_M short of it: v x latency + v^2 / (2 BRAKE) = the room left (robot_lanes.stop_speed) -- latency =
 *   BASE_LATENCY_S 0.4 (the board's 0.3 s command lag + a 100 ms tick) + the scan's OWN age on that tick (review round 2:
 *   a fixed 0.5 budgeted 0.1 s of age while a scan may be 0.6 s old -- simulated, she stopped 1-5 cm short or touched),
 *   BRAKE 0.5 = under the median 0.56 measured. Full speed from ~0.5 m off the face with a fresh scan, nothing forward at
 *   0.15. Turning on the spot is not checked (as the pulses' never was).
 *   No return ahead at all (no valid point anywhere in front) or a stale scan = not clear (the pulses' rule, review 3).
 * - backward: slow, VBACK 0.12 m/s at most (owner 30 Nov ~21:30 "ทำให้มันสามารถเดินถอยหลังได้ดิ"; it was refused). The
 *   lidar sees nothing behind her (218 deg) -- no cap from it there: the one holding the pad looks behind her. Slow so a
 *   bump is a bump: 0.12 stops in ~5 cm (0.12^2 / (2 x 0.56) + 0.3 s lag x 0.12 = 0.05 m). Her backing walks run 0.06-0.08
 *   (board_walk BACK_SPEED / BACK_FAST_SPEED) -- 0.12 is new for this robot backwards. The stick left still turns her body
 *   left (counter-clockwise) going backwards too, as it does standing.
 */
final class FaceDriveMath {
    static final double VMAX = 0.40;
    static final double VBACK = 0.12;
    static final double ACCEL = 0.45, DECEL = 0.80;
    static final double W_SPOT = 0.80, W_AT_VMAX = 0.50;
    static final double W_ACCEL = 1.6, W_DECEL = 2.4;
    static final double FACE_M = 0.30, HALF_STRIP = 0.44, RANGE_M = 3.0;
    static final int MIN_PTS = 3;
    static final double STOP_FREE_M = 0.15, BASE_LATENCY_S = 0.4, BRAKE = 0.5;
    /** The strip bends no tighter than a 0.5 m radius (a creep with a full turn would otherwise bend it round her). */
    static final double KAPPA_MAX = 2.0;
    /** Under this a command is zero (a ramp's tail is not a crawl the board keeps up). */
    static final double SETTLE = 0.005;

    private FaceDriveMath() {}

    /** One axis of the stick, 0..1 by its sign, past the dead zone; gentle at the start of its travel (fine control
     *  near a guest), the whole of it at the end. The arrows give -1/0/1: the whole. */
    static double shape(float value, float deadZone) {
        if (Float.isNaN(value)) return 0.0;
        double a = Math.abs(value);
        if (a <= deadZone) return 0.0;
        double s = Math.min(1.0, (a - deadZone) / (1.0 - deadZone));
        s = 0.4 * s + 0.6 * s * s * s;
        return Math.copySign(s, value);
    }

    /** [vx m/s, omega rad/s] the stick asks: up = -Y = forward to VMAX, down = backward to VBACK, left = -X = a positive
     *  turn (counter-clockwise, the board's yaw sense: scripts/walk_sim.py yaw += w * dt, as board_walk's turns run on
     *  the robot). */
    static double[] target(float x, float y, float deadZone) {
        double along = -shape(y, deadZone) + 0.0;          // (+ 0.0: no "-0.0" on the wire)
        double turn = -shape(x, deadZone) + 0.0;
        double vx = along >= 0.0 ? VMAX * along : VBACK * along;
        return new double[] {vx, turnLimit(vx) * turn};
    }

    /** The most turn at this speed: W_SPOT standing, W_AT_VMAX at the top (by its size, either way). */
    static double turnLimit(double vx) {
        double f = Math.max(0.0, Math.min(1.0, Math.abs(vx) / VMAX));
        return W_SPOT - (W_SPOT - W_AT_VMAX) * f;
    }

    /**
     * Metres of room ahead of her front face in her strip, from one scan in her own frame (x forward, y left, metres; the
     * lidar at the origin): +Infinity = nothing in the strip within RANGE_M; NaN = no valid return anywhere in front of
     * her (a blind lidar is not a clear way). `n` points of xs/ys are read.
     */
    static double frontFree(double[] xs, double[] ys, int n) {
        return frontFree(xs, ys, n, 0.0);
    }

    /** The strip bent along a curve of `kappa` (1/m, + = to her left: omega / vx), clipped to ±KAPPA_MAX. */
    static double frontFree(double[] xs, double[] ys, int n, double kappa) {
        double bend = Double.isFinite(kappa) ? Math.max(-KAPPA_MAX, Math.min(KAPPA_MAX, kappa)) : 0.0;
        boolean anyAhead = false;
        double[] near = new double[MIN_PTS];
        java.util.Arrays.fill(near, Double.POSITIVE_INFINITY);
        for (int i = 0; i < n; i++) {
            double x = xs[i], y = ys[i];
            if (!Double.isFinite(x) || !Double.isFinite(y)) continue;
            if (x > 0.0) anyAhead = true;
            if (x <= FACE_M || x >= RANGE_M) continue;
            boolean straight = Math.abs(y) <= HALF_STRIP;
            boolean bent = Math.abs(y - bend * x * x / 2.0) <= HALF_STRIP;
            if (!straight && !bent) continue;
            // keep the MIN_PTS nearest, sorted
            for (int k = 0; k < MIN_PTS; k++) {
                if (x < near[k]) {
                    System.arraycopy(near, k, near, k + 1, MIN_PTS - k - 1);
                    near[k] = x;
                    break;
                }
            }
        }
        if (!anyAhead) return Double.NaN;
        double third = near[MIN_PTS - 1];
        return Double.isInfinite(third) ? Double.POSITIVE_INFINITY : third - FACE_M;
    }

    /** The fastest forward speed that still stops STOP_FREE_M short of what is `free` metres ahead of her face, read
     *  `scanAgeS` seconds ago (robot_lanes.stop_speed with BASE_LATENCY_S + that age). NaN (blind / no fresh scan) =
     *  nothing. */
    static double forwardCap(double free, double scanAgeS) {
        if (Double.isNaN(free)) return 0.0;
        if (Double.isInfinite(free)) return VMAX;
        double room = free - STOP_FREE_M;
        if (room <= 0.0) return 0.0;
        double age = Double.isFinite(scanAgeS) ? Math.max(0.0, scanAgeS) : 1.0;
        double at = BRAKE * (BASE_LATENCY_S + age);
        return Math.min(VMAX, -at + Math.sqrt(at * at + 2.0 * BRAKE * room));
    }

    /** The curve the strip bends along for this command: omega / vx (1/m), 0 when barely moving (no curve to follow). */
    static double kappa(double vx, double omega) {
        return vx > 0.05 ? omega / vx : 0.0;
    }

    /** cur toward want in dt seconds: `up` while its size grows (same sign), `down` while it shrinks or turns over. */
    static double approach(double cur, double want, double up, double down, double dt) {
        if (cur == want || dt <= 0) return cur;
        boolean growing = Math.abs(want) > Math.abs(cur) && (cur == 0.0 || Math.signum(want) == Math.signum(cur));
        double step = (growing ? up : down) * dt;
        double next = want > cur ? Math.min(want, cur + step) : Math.max(want, cur - step);
        return Math.abs(next) < SETTLE ? 0.0 : next;
    }

    /**
     * One tick: from what was commanded (vx, w) toward what the stick asks (wantVx, wantW) in dt seconds, forward held
     * under the lidar's cap -- AT ONCE, not eased (something ahead is not a stick let go: the board brakes at its own
     * rate) -- backward never past VBACK, and the turn under its limit at that speed. [vx, omega].
     */
    static double[] step(double vx, double w, double wantVx, double wantW, double cap, double dt) {
        double want = Math.max(-VBACK, Math.min(VMAX, wantVx));
        double nextVx = approach(vx, want, ACCEL, DECEL, dt);
        nextVx = Math.max(-VBACK, Math.min(nextVx, Math.max(0.0, cap)));
        if (Math.abs(nextVx) < SETTLE) nextVx = 0.0;
        double nextW = approach(w, wantW, W_ACCEL, W_DECEL, dt);
        double limit = turnLimit(nextVx);
        nextW = Math.max(-limit, Math.min(limit, nextW));
        if (Math.abs(nextW) < SETTLE) nextW = 0.0;
        return new double[] {nextVx, nextW};
    }
}

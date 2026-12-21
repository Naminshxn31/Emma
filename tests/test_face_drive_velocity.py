"""The gamepad's drive with her face up as the board's velocity control (owner 30 Nov ~21:10 after the first drive:
"เวลาโค้งเหมือนจะต้องหยุดก่อนค่อยโค้งดูไม่สมูทเลย", then ~21:30 "ทำให้มันสามารถเดินถอยหลังได้ดิ").

FaceDriveMath (the stick -> a speed and a turn, eased, under the lidar) and BoardVelocity (the SDK port's velocity
control, app/slamware_sdk.py's protocol) are COMPILED and RUN with the plain JDK -- BoardVelocity against a fake board on
a local socket. MainActivity's loop is Android: its rules are read from the source.
"""
from __future__ import annotations

import subprocess

import pytest

from tests.test_emma_robot_body_nav_app import MAIN, SRC, _javac, code_only, method, read

MATH = SRC / "FaceDriveMath.java"
LINK = SRC / "BoardVelocity.java"

HARNESS = r"""
package com.emma.robot.control;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.atomic.*;

public class FaceDriveHarness {
    static void p(String k, Object v) { System.out.println(k + "=" + v); }
    static String f(double d) { return String.format(Locale.US, "%.4f", d); }
    static String v(double[] a) { return f(a[0]) + "," + f(a[1]); }

    /** A board on a local socket: velocitycontrol hands out `current`, setvelocity to it = done, to anything else =
     *  operation_fail. `mode`: "ok", "silent" (no answers), "late" (an answer to an older request first), "close". */
    static class Board implements Runnable {
        final ServerSocket server;
        final List<String> got = Collections.synchronizedList(new ArrayList<>());
        final AtomicLong current = new AtomicLong(7);
        final AtomicLong live = new AtomicLong(0);
        volatile boolean deleteWorks = true;
        /** The other driver's renew: the next DELETE leaves this id live instead of nothing (then 0). */
        final AtomicLong renewTo = new AtomicLong(0);
        volatile String mode = "ok";
        /** The REST DELETE of the current action, as MainActivity's Preempt sends it. */
        void delete() {
            got.add("{\"command\": \"DELETE\"}");
            if (!deleteWorks) return;
            long next = renewTo.getAndSet(0);
            live.set(next);
        }
        Board() throws IOException { server = new ServerSocket(0, 5, InetAddress.getByName("127.0.0.1")); }
        int port() { return server.getLocalPort(); }
        public void run() {
            while (!server.isClosed()) {
                try (Socket s = server.accept()) {
                    InputStream in = s.getInputStream();
                    OutputStream out = s.getOutputStream();
                    ByteArrayOutputStream buf = new ByteArrayOutputStream();
                    int c;
                    while ((c = in.read()) >= 0) {
                        buf.write(c);
                        String text = buf.toString("UTF-8");
                        if (!text.endsWith("\r\n\r\n")) continue;
                        buf.reset();
                        String raw = text.substring(0, text.length() - 4);
                        got.add(raw);
                        if ("close".equals(mode)) { s.close(); break; }
                        if ("silent".equals(mode)) continue;
                        Map<?, ?> msg = (Map<?, ?>) BoardVelocity.MiniJson.parse(raw);
                        long rid = ((Number) msg.get("request_id")).longValue();
                        String command = (String) msg.get("command");
                        String result;
                        if ("velocitycontrol".equals(command)) {
                            live.set(current.get());
                            result = "{\"id\": " + current.get() + ", \"action_type\": 12, \"code\": 1}";
                        } else if ("getcurrentaction".equals(command)) {
                            long id = live.get();
                            result = "{\"action_name\": \"\", \"action_type\": " + (id > 0 ? 12 : 0) + ", \"code\": 1, \"id\": "
                                    + id + ", \"timestamp\": 0}";
                        } else if ("setvelocity".equals(command)) {
                            long id = ((Number) ((Map<?, ?>) msg.get("args")).get("id")).longValue();
                            result = id == current.get() ? "{\"codestr\": \"done\", \"code\": 1}"
                                                         : "{\"codestr\": \"operation_fail\", \"code\": -2}";
                        } else {
                            result = "{\"codestr\": \"value\"}";
                        }
                        if ("late".equals(mode)) {
                            out.write(("{\"request_id\": " + (rid - 1) + ", \"result\": {\"codestr\": \"operation_fail\"}}\r\n\r\n")
                                    .getBytes(StandardCharsets.UTF_8));
                        }
                        out.write(("{\"request_id\": " + rid + ", \"result\": " + result + "}\r\n\r\n").getBytes(StandardCharsets.UTF_8));
                        out.flush();
                    }
                } catch (IOException e) {
                    // next client
                }
            }
        }
        String commands() {
            StringBuilder b = new StringBuilder();
            synchronized (got) {
                for (String raw : got) {
                    Map<?, ?> m = (Map<?, ?>) BoardVelocity.MiniJson.parse(raw);
                    if (b.length() > 0) b.append(';');
                    b.append(m.get("command"));
                    if ("setvelocity".equals(m.get("command"))) {
                        Map<?, ?> a = (Map<?, ?>) m.get("args");
                        b.append('(').append(((Number) a.get("id")).longValue()).append(',')
                         .append(f(((Number) a.get("vx")).doubleValue())).append(',')
                         .append(f(((Number) a.get("omega")).doubleValue())).append(')');
                    }
                }
            }
            return b.toString();
        }
    }

    public static void main(String[] args) throws Exception {
        float dz = 0.38f;
        // ---- the stick
        p("t.forward", v(FaceDriveMath.target(0f, -1f, dz)));
        p("t.back", v(FaceDriveMath.target(0f, 1f, dz)));
        p("t.left", v(FaceDriveMath.target(-1f, 0f, dz)));
        p("t.right", v(FaceDriveMath.target(1f, 0f, dz)));
        p("t.fwd_left", v(FaceDriveMath.target(-1f, -1f, dz)));
        p("t.back_left", v(FaceDriveMath.target(-1f, 1f, dz)));
        p("t.dead", v(FaceDriveMath.target(0.3f, -0.37f, dz)));
        p("t.half", v(FaceDriveMath.target(0f, -0.69f, dz)));
        p("t.nan", v(FaceDriveMath.target(Float.NaN, Float.NaN, dz)));
        // ---- the lidar ahead: room off her front face in her strip, and the speed that still stops short of it
        p("cap.nan", f(FaceDriveMath.forwardCap(Double.NaN, 0.0)));
        p("cap.inf", f(FaceDriveMath.forwardCap(Double.POSITIVE_INFINITY, 0.0)));
        p("cap.0.10", f(FaceDriveMath.forwardCap(0.10, 0.0)));
        p("cap.0.15", f(FaceDriveMath.forwardCap(0.15, 0.0)));
        p("cap.0.20", f(FaceDriveMath.forwardCap(0.20, 0.0)));
        p("cap.0.30", f(FaceDriveMath.forwardCap(0.30, 0.0)));
        p("cap.0.60", f(FaceDriveMath.forwardCap(0.60, 0.0)));
        p("cap.0.30.aged", f(FaceDriveMath.forwardCap(0.30, 0.5)));
        p("cap.0.60.aged", f(FaceDriveMath.forwardCap(0.60, 0.6)));
        p("kappa", f(FaceDriveMath.kappa(0.4, 0.5)) + "," + f(FaceDriveMath.kappa(0.02, 0.8)));
        // a curve to her left (R 0.8): the inner side 0.6 m out ahead is in her path, the straight strip misses it
        double[] lx = {0.6, 0.61, 0.62, 5.0}, ly = {0.6, 0.6, 0.6, 0};
        p("bent.straight", f(FaceDriveMath.frontFree(lx, ly, 4, 0.0)));
        p("bent.left", f(FaceDriveMath.frontFree(lx, ly, 4, 1.25)));
        p("bent.right", f(FaceDriveMath.frontFree(lx, ly, 4, -1.25)));
        p("bent.clip", f(FaceDriveMath.frontFree(new double[] {0.6, 0.61, 0.62}, new double[] {1.4, 1.4, 1.4}, 3, 100.0)));
        // ...and never LESS than the straight strip: what her outer front corner sweeps on the curve (review round 3)
        p("bent.ahead", f(FaceDriveMath.frontFree(new double[] {0.9, 0.91, 0.92}, new double[] {0, 0, 0}, 3, 1.25)));
        p("bent.outer", f(FaceDriveMath.frontFree(new double[] {0.5, 0.51, 0.52}, new double[] {-0.3, -0.3, -0.3}, 3, 2.0)));
        p("free.none", f(FaceDriveMath.frontFree(new double[0], new double[0], 0)));
        p("free.behind", f(FaceDriveMath.frontFree(new double[] {-1, -2, -0.5}, new double[] {0, 0.1, -0.2}, 3)));
        p("free.one", f(FaceDriveMath.frontFree(new double[] {0.5, 5.0}, new double[] {0, 0}, 2)));
        p("free.three", f(FaceDriveMath.frontFree(new double[] {0.8, 0.6, 0.7, 5.0}, new double[] {0, 0.1, -0.1, 0}, 4)));
        // a chair leg 0.40 m to the side, half a metre ahead: outside the old ±35 deg cone (39 deg), inside her strip
        p("free.leg", f(FaceDriveMath.frontFree(new double[] {0.5, 0.51, 0.52, 5.0}, new double[] {0.40, 0.40, 0.41, 0}, 4)));
        p("free.wide", f(FaceDriveMath.frontFree(new double[] {0.5, 0.51, 0.52, 5.0}, new double[] {0.50, 0.50, 0.50, 0}, 4)));
        // beside her body (not past the front face) and beyond the range: not hers
        p("free.beside", f(FaceDriveMath.frontFree(new double[] {0.2, 0.25, 0.29, 5.0}, new double[] {0.3, 0.3, 0.3, 0}, 4)));
        p("free.far", f(FaceDriveMath.frontFree(new double[] {3.5, 3.6, 3.7}, new double[] {0, 0, 0}, 3)));
        p("free.nan_pts", f(FaceDriveMath.frontFree(new double[] {Double.NaN, 0.6, 0.6, 0.6}, new double[] {0, 0, Double.NaN, 0}, 4)));
        // ---- easing: up from standstill at 0.45 m/s^2, ticks of 0.1 s
        double[] s = {0, 0};
        int ticks = 0;
        while (s[0] < 0.40 && ticks < 100) { s = FaceDriveMath.step(s[0], s[1], 0.40, 0, 0.40, 0.1); ticks++; }
        p("up.first", f(FaceDriveMath.step(0, 0, 0.40, 0, 0.40, 0.1)[0]));
        p("up.ticks", ticks);
        // let go: down at 0.8
        ticks = 0;
        while (s[0] > 0 && ticks < 100) { s = FaceDriveMath.step(s[0], s[1], 0, 0, 0.40, 0.1); ticks++; }
        p("release.ticks", ticks);
        // something ahead: at once, not eased
        p("cap.at_once", v(FaceDriveMath.step(0.40, 0, 0.40, 0, 0.0, 0.1)));
        p("cap.lower", v(FaceDriveMath.step(0.40, 0, 0.40, 0, 0.10, 0.1)));
        // backwards: eased, never past VBACK, and allowed with the way ahead blocked
        s = new double[] {0, 0};
        double least = 0;
        for (int i = 0; i < 50; i++) { s = FaceDriveMath.step(s[0], s[1], -1.0, 0, 0.0, 0.1); least = Math.min(least, s[0]); }
        p("back.least", f(least));
        p("back.first", f(FaceDriveMath.step(0, 0, -0.12, 0, 0.0, 0.1)[0]));
        // forward to backward: through zero
        s = new double[] {0.30, 0};
        double min = 1;
        for (int i = 0; i < 30; i++) { s = FaceDriveMath.step(s[0], s[1], -0.12, 0, 0.40, 0.1); min = Math.min(min, s[0]); }
        p("flip.end", f(s[0]));
        // the turn under its limit at speed, eased in
        p("turn.at_speed", v(FaceDriveMath.step(0.40, 0.80, 0.40, 0.80, 0.40, 0.1)));
        p("turn.first", v(FaceDriveMath.step(0, 0, 0, 0.80, 0.40, 0.1)));
        p("turn.flip", v(FaceDriveMath.step(0, 0.50, 0, -0.50, 0.40, 0.1)));
        p("dt0", v(FaceDriveMath.step(0.2, 0.3, 0.4, 0.8, 0.40, 0.0)));

        // ---- the board
        AtomicLong clock = new AtomicLong(1000);
        Board board = new Board();
        Thread t = new Thread(board);
        t.setDaemon(true);
        t.start();
        BoardVelocity.Preempt preempt = board::delete;
        BoardVelocity link = new BoardVelocity("127.0.0.1", board.port(), 600, clock::get, preempt);
        p("b1.sent", link.set(0.1, 0.2));
        p("b1.raw0", board.got.get(1));
        p("b1.raw1", board.got.get(2));
        p("b1.cmds", board.commands());
        clock.addAndGet(500);
        p("b2.sent", link.set(0.2, 0.0));
        clock.addAndGet(1500);          // longer than the watchdog's second: take it up again, a zero
        board.got.clear();
        p("b3.sent", link.set(0.3, 0.1));
        p("b3.cmds", board.commands());
        p("b3.renewals", link.renewals);
        // a person took it (B / the robot's screen DELETE): operation_fail, nothing taken back
        board.current.set(8);
        board.live.set(0);
        board.got.clear();
        clock.addAndGet(100);
        p("b4.sent", link.set(0.3, 0.1));
        p("b4.cmds", board.commands());
        board.got.clear();
        link.stop(true);
        p("b4.stop_cmds", board.commands());
        // a fresh link, stopped normally: a zero
        BoardVelocity two = new BoardVelocity("127.0.0.1", board.port(), 600, clock::get, preempt);
        p("b5.sent", two.set(0.15, 0.0));
        board.got.clear();
        two.stop(false);
        p("b5.stop_cmds", board.commands());
        // idle past the watchdog's second: the stop sends nothing (a zero into an ended id starts a lingering action)
        BoardVelocity idle = new BoardVelocity("127.0.0.1", board.port(), 600, clock::get, preempt);
        idle.set(0.1, 0.0);
        clock.addAndGet(1500);
        board.got.clear();
        idle.stop(false);
        p("b12.stop_cmds", board.commands());
        // another driver's live action (a card's walk): ended first, never joined
        board.live.set(99);
        board.current.set(9);
        board.got.clear();
        BoardVelocity over = new BoardVelocity("127.0.0.1", board.port(), 600, clock::get, preempt);
        p("b10.sent", over.set(0.2, 0.0));
        p("b10.cmds", board.commands());
        p("b10.preempted", over.preempted);
        // ...and a renew of its OWN action later is not a takeover
        clock.addAndGet(1200);
        board.got.clear();
        p("b10b.sent", over.set(0.2, 0.0));
        p("b10b.cmds", board.commands());
        over.close();
        // the other action will not end: nothing of ours is sent, an exception
        board.live.set(77);
        board.deleteWorks = false;
        board.got.clear();
        BoardVelocity stuck = new BoardVelocity("127.0.0.1", board.port(), 600, clock::get, preempt);
        try { stuck.set(0.2, 0.0); p("b11", "no exception"); }
        catch (BoardVelocity.BaseBusyException e) { p("b11", "busy"); }
        catch (IOException e) { p("b11", "io"); }
        p("b11.deletes", board.commands().split("DELETE", -1).length - 1);
        p("b11.has_velocity", board.commands().contains("velocitycontrol") || board.commands().contains("setvelocity"));
        stuck.close();
        board.deleteWorks = true;
        board.live.set(0);
        // the card's VelocitySession renews on its operation_fail: a NEW live id after the first DELETE -- cancelled too
        board.live.set(55);
        board.renewTo.set(56);
        board.current.set(10);
        board.got.clear();
        BoardVelocity again = new BoardVelocity("127.0.0.1", board.port(), 600, clock::get, preempt);
        p("b13.sent", again.set(0.2, 0.0));
        p("b13.cmds", board.commands());
        p("b13.preempted", again.preempted);
        again.close();
        // stopped before / during the takeover: nothing of ours, and a stopped drive leaves the other action alone
        board.live.set(66);
        board.got.clear();
        BoardVelocity quit = new BoardVelocity("127.0.0.1", board.port(), 600, clock::get, preempt);
        quit.wantedWhile(() -> false);
        try { quit.set(0.2, 0.0); p("b14", "no exception"); }
        catch (BoardVelocity.StoppedException e) { p("b14", "stopped"); }
        catch (IOException e) { p("b14", "io"); }
        p("b14.cmds", board.commands());
        quit.close();
        board.live.set(0);
        // a late answer to an earlier request is skipped
        BoardVelocity three = new BoardVelocity("127.0.0.1", board.port(), 600, clock::get, preempt);
        three.set(0.0, 0.0);
        board.mode = "late";
        p("b6.sent", three.set(0.1, 0.0));
        three.close();
        // no answer: an exception within the timeout
        board.mode = "ok";
        BoardVelocity four = new BoardVelocity("127.0.0.1", board.port(), 300, clock::get, preempt);
        four.set(0.0, 0.0);
        board.mode = "silent";
        long t0 = System.nanoTime();
        try { four.set(0.1, 0.0); p("b7", "no exception"); }
        catch (SocketTimeoutException e) { p("b7", "timeout " + ((System.nanoTime() - t0) / 1_000_000L < 2000)); }
        four.close();
        // the board closes the link
        board.mode = "ok";
        BoardVelocity five = new BoardVelocity("127.0.0.1", board.port(), 600, clock::get, preempt);
        five.set(0.0, 0.0);
        board.mode = "close";
        try { five.set(0.1, 0.0); p("b8", "no exception"); }
        catch (IOException e) { p("b8", "io"); }
        five.close();
        // nobody there: the first set throws
        int dead;
        try (ServerSocket gone = new ServerSocket(0)) { dead = gone.getLocalPort(); }
        BoardVelocity six = new BoardVelocity("127.0.0.1", dead, 300, clock::get, preempt);
        try { six.set(0.1, 0.0); p("b9", "no exception"); }
        catch (IOException e) { p("b9", "io"); }
        p("json", BoardVelocity.MiniJson.parse("{\"a\": [1, -2.5e1, \"x\\\"y\\u0041\"], \"b\": null, \"c\": true}"));
        board.server.close();
    }
}
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory) -> dict[str, str]:
    tools = _javac()
    if tools is None:
        pytest.skip("no JDK found: FaceDriveMath / BoardVelocity were NOT compiled or run -- the drive's speeds, its "
                    "lidar cap, reverse and the board protocol are unchecked beyond the source-text tests")
    javac, java = tools
    work = tmp_path_factory.mktemp("facedrive")
    (work / "FaceDriveHarness.java").write_text(HARNESS, encoding="utf-8")
    out = work / "out"
    subprocess.run([javac, "-encoding", "UTF-8", "-d", str(out), str(MATH), str(LINK), str(work / "FaceDriveHarness.java")],
                   check=True, capture_output=True, encoding="utf-8", timeout=120)
    done = subprocess.run([java, "-cp", str(out), "com.emma.robot.control.FaceDriveHarness"],
                          check=True, capture_output=True, encoding="utf-8", timeout=60)
    return dict(line.partition("=")[::2] for line in done.stdout.splitlines())


def pair(text: str) -> tuple[float, float]:
    a, b = text.split(",")
    return float(a), float(b)


def test_the_stick_asks_a_speed_and_a_turn_together(run):
    assert pair(run["t.forward"]) == (0.40, 0.0)
    assert "-0.0000" not in run["t.forward"] + run["t.left"] + run["t.dead"], "no -0.0 on the wire"
    assert pair(run["t.back"]) == (-0.12, 0.0), "backward, slow (owner 30 Nov ~21:30)"
    assert pair(run["t.left"]) == (0.0, 0.80), "left = counter-clockwise = a positive turn"
    assert pair(run["t.right"]) == (0.0, -0.80)
    # the curve: forward AND a turn in one command -- what moveBy's one-direction pulses could not do
    assert pair(run["t.fwd_left"]) == (0.40, 0.50), "at full speed the turn eases to W_AT_VMAX"
    vx, w = pair(run["t.back_left"])
    assert vx == -0.12 and 0.5 < w <= 0.80, "the body still turns left going backwards"
    assert pair(run["t.dead"]) == (0.0, 0.0), "inside the dead zone: nothing"
    assert pair(run["t.nan"]) == (0.0, 0.0)
    half = pair(run["t.half"])[0]
    assert 0.0 < half < 0.40 * 0.5, "gentle near the start of the travel (fine control by a guest)"


def test_the_lidar_ahead_caps_forward_only(run):
    assert float(run["cap.nan"]) == 0.0, "blind / no fresh scan = not clear"
    assert float(run["cap.inf"]) == pytest.approx(0.40), "nothing in her strip within range: full speed"
    assert float(run["cap.0.10"]) == 0.0 and float(run["cap.0.15"]) == 0.0, "nothing forward 0.15 m off her face"
    # v x 0.4 s (+ the scan's age) + v^2 / (2 x 0.5) = the room past 0.15 (robot_lanes.stop_speed)
    assert float(run["cap.0.30"]) == pytest.approx(-0.2 + (0.04 + 0.15) ** 0.5, abs=1e-4)
    assert float(run["cap.0.60"]) == pytest.approx(0.40)
    # the scan's own age is braking time too (review round 2): v x (0.4 + age) + v^2 / (2 x 0.5) = the room
    def cap(room, age):
        at = 0.5 * (0.4 + age)
        return -at + (at * at + room) ** 0.5
    assert float(run["cap.0.20"]) == pytest.approx(cap(0.05, 0.0), abs=1e-4)
    assert float(run["cap.0.30.aged"]) == pytest.approx(cap(0.15, 0.5), abs=1e-4)
    assert float(run["cap.0.30.aged"]) < float(run["cap.0.30"])
    assert float(run["cap.0.60.aged"]) == pytest.approx(cap(0.45, 0.6), abs=1e-4)
    assert float(run["cap.0.60.aged"]) < 0.40
    # the strip bends with the curve she is on (omega / vx; none while barely moving)
    k1, k2 = pair(run["kappa"])
    assert k1 == pytest.approx(1.25) and k2 == 0.0
    assert run["bent.straight"] == "Infinity", "0.6 to the side is outside the straight strip"
    assert float(run["bent.left"]) == pytest.approx(0.32), "a curve to the left: its inner side is in her way"
    assert run["bent.right"] == "Infinity"
    assert run["bent.clip"] == "Infinity", "the bend no tighter than a 0.5 m radius"
    assert float(run["bent.ahead"]) == pytest.approx(0.62), "dead ahead on a full curve still counts (the union)"
    assert float(run["bent.outer"]) == pytest.approx(0.22), "the outer side of the curve still counts"
    # the room is measured from her FRONT FACE (0.30 ahead of the lidar at her centre), in her strip (0.44 a side),
    # the third-nearest return (review 30 Nov: the first draft's stop at 0.25 from the lidar was inside her body)
    assert run["free.none"] == "NaN" and run["free.behind"] == "NaN", "nothing seen in front = blind, not clear"
    assert run["free.one"] == "Infinity", "one return is dust on the window"
    assert float(run["free.three"]) == pytest.approx(0.50)
    assert float(run["free.leg"]) == pytest.approx(0.22), "a leg 39 deg off the axis -- the old cone missed it"
    assert run["free.wide"] == "Infinity", "0.50 to the side passes her arms"
    assert run["free.beside"] == "Infinity", "beside her body is not ahead of it"
    assert run["free.far"] == "Infinity"
    assert run["free.nan_pts"] == "Infinity", "unreadable points are not returns"
    # something ahead: at once, not eased
    assert pair(run["cap.at_once"]) == (0.0, 0.0) and pair(run["cap.lower"])[0] == pytest.approx(0.10)
    # backward is NOT capped by the way ahead (blind behind: the one with the pad looks)
    assert float(run["back.first"]) < 0.0


def test_it_eases_in_and_out(run):
    assert float(run["up.first"]) == pytest.approx(0.045), "0.45 m/s^2 x 0.1 s"
    assert int(run["up.ticks"]) == 9, "standstill to 0.40 in ~0.9 s"
    assert int(run["release.ticks"]) == 5, "let go: 0.40 to zero in 0.5 s (0.8 m/s^2)"
    assert float(run["back.least"]) == pytest.approx(-0.12), "never past VBACK backwards"
    assert float(run["flip.end"]) == pytest.approx(-0.12), "forward to backward goes through zero to VBACK"
    vx, w = pair(run["turn.at_speed"])
    assert vx == pytest.approx(0.40) and w == pytest.approx(0.50), "the turn held to its limit at speed"
    assert pair(run["turn.first"]) == (0.0, pytest.approx(0.16)), "1.6 rad/s^2 x 0.1 s"
    assert pair(run["turn.flip"])[1] == pytest.approx(0.26), "turning over eases at 2.4 rad/s^2"
    assert pair(run["dt0"]) == (0.2, 0.3), "no time = no change"


def test_the_board_protocol(run):
    # velocitycontrol takes the bare string; setvelocity numbers with a point (Python's json wrote them so)
    assert run["b1.sent"] == "SENT"
    assert '"args": "not_monitored", "command": "velocitycontrol"' in run["b1.raw0"]
    assert '"id": 7, "vx": 0.1000, "vy": 0.0, "omega": 0.2000' in run["b1.raw1"]
    assert run["b1.cmds"] == "getcurrentaction;velocitycontrol;setvelocity(7,0.1000,0.2000)"
    assert run["b2.sent"] == "SENT"
    # longer than the watchdog's second since the last good send: taken up again with a zero, the caller eases up
    assert run["b3.sent"] == "RENEWED"
    assert run["b3.cmds"] == "getcurrentaction;velocitycontrol;setvelocity(7,0.0000,0.0000)", "its own action: no takeover"
    assert run["b3.renewals"] == "1"
    # a person took it: TAKEN, and nothing taken back -- not on the send, not on the stop
    assert run["b4.sent"] == "TAKEN" and run["b4.cmds"] == "setvelocity(7,0.3000,0.1000)"
    assert run["b4.stop_cmds"] == ""
    # an ordinary stop: one zero
    assert run["b5.sent"] == "SENT" and run["b5.stop_cmds"] == "setvelocity(8,0.0000,0.0000)"
    assert run["b6.sent"] == "SENT", "a late answer to an earlier request is not this one's"
    assert run["b12.stop_cmds"] == "", "idle past the watchdog: no zero into an ended id"
    # another driver's live action: DELETEd and waited out, then our own -- never shared (review 30 Nov)
    assert run["b10.sent"] == "SENT" and run["b10.preempted"] == "1"
    assert run["b10.cmds"] == "getcurrentaction;DELETE;getcurrentaction;velocitycontrol;setvelocity(9,0.2000,0.0000)"
    assert run["b10b.sent"] == "RENEWED" and "DELETE" not in run["b10b.cmds"], "its own action taken up again"
    assert run["b11"] == "busy" and run["b11.has_velocity"] == "false", "the other action stays: nothing of ours sent"
    assert 1 <= int(run["b11.deletes"]) <= 4, "cancelled again while it stays, a bounded number of times"
    # the other driver renewing on its operation_fail: its new action is cancelled too (review round 2)
    assert run["b13.sent"] == "SENT" and run["b13.preempted"] == "2"
    assert run["b13.cmds"] == ("getcurrentaction;DELETE;getcurrentaction;DELETE;getcurrentaction;velocitycontrol;"
                               "setvelocity(10,0.2000,0.0000)")
    # a drive stopped already: another driver's action left alone, nothing of ours
    assert run["b14"] == "stopped" and run["b14.cmds"] == "getcurrentaction"
    assert run["b7"] == "timeout true" and run["b8"] == "io" and run["b9"] == "io"
    js = run["json"]
    assert "a=[1.0, -25.0, x\"yA]" in js and "b=null" in js and "c=true" in js, "the reply reader: arrays, numbers, escapes"


def test_the_activity_drives_with_velocity_with_her_face_up():
    src = code_only(read(MAIN))
    # the face drive never reaches moveBy's pulses
    pump = method(src, "private void startPumpIfReady()")
    assert pump.index("if (faceDrive) {") < pump.index("io.execute(() -> driveLoop(run));")
    assert "startFaceVelocity();" in pump[:pump.index("io.execute")]
    loop0 = method(src, "private void driveLoop(int run)")
    assert "direction == commandDirection && !faceDrive)" in loop0
    # the stick with her face up: read every tick by the loop -- no stopMotion (its DELETE would end the board's action
    # every time the stick came back to centre), no direction, no generation
    motion = method(src, "public boolean dispatchGenericMotionEvent(MotionEvent event)")
    face = motion[motion.index("if (faceDrive) {"):motion.index("int next = directionFromAxes(lastX, lastY);")]
    assert "MotionEvent.AXIS_HAT_X" in face and "startFaceVelocity();" in face and "return true;" in face
    for banned in ("stopMotion(", "generation.", "direction ="):
        assert banned not in face
    # its own thread, one loop at a time, ended with the drive or a newer arming
    start = method(src, "private void startFaceVelocity()")
    assert "faceVelRunning.compareAndSet(false, true)" in start and "faceVelIo.execute(" in start
    live = method(src, "private boolean faceVelocityLive(int attempt)")
    assert "faceDrive && screenArmed && controllerConnected && !operatorVisible" in live
    assert "attempt == faceDriveAttempt.get()" in live
    loop = method(src, "private void faceVelocityLoop(int attempt)")
    assert "io.execute" not in loop, "never on io (the arm's work and the stops run there)"
    assert "FaceDriveMath.target(lastX, lastY, STICK_DEAD_ZONE)" in loop
    assert "FaceDriveMath.forwardCap(front, age)" in loop and "FaceScan scan = faceFrontScan();" in loop
    assert "FaceDriveMath.frontFree(scan.xs, scan.ys, scan.n, FaceDriveMath.kappa(vx, w))" in loop
    assert "double age = scan == null ? 0.0 : (now - scan.at) / 1000.0;" in loop
    # a stop during the takeover's wait sends nothing; its own failure says what it is; the exits where the base is
    # someone else's do not DELETE (review round 2)
    assert "link.wantedWhile(() -> faceVelocityLive(attempt));" in loop
    assert "} catch (BoardVelocity.StoppedException e) {" in loop
    stopped = loop[loop.index("} catch (BoardVelocity.StoppedException e) {"):loop.index("} catch (Exception e) {")]
    assert "DELETE" not in stopped and "stopFaceDrive" not in stopped
    assert "e instanceof BoardVelocity.BaseBusyException" in loop
    assert loop.count(", false);") >= 3, "taken / failed / the app's walk: stopFaceDrive(.., false)"
    # a hand out: zero asked (the pageant's exception lives in faceDriveHeld)
    held = loop[loop.index("if (faceDriveHeld()) {"):loop.index("double front")]
    assert "want[0] = 0.0;" in held and "want[1] = 0.0;" in held
    # nothing asked and nothing moving: nothing sent
    assert "next[0] == 0.0 && next[1] == 0.0 && vx == 0.0 && w == 0.0" in loop
    # 'moving' reaches the server before the wheels do
    assert loop.index("bodyOrNavChanged(false);") < loop.index("link.set(next[0], next[1])")
    assert "if (!faceVelocityLive(attempt)) break;" in loop[:loop.index("link.set(next[0], next[1])")]
    # a person took the base: the drive ends, nothing taken back; the link failing: DELETE, the drive ends
    taken = loop[loop.index("if (sent == BoardVelocity.Sent.TAKEN) {"):]
    assert "taken = true;" in taken[:200] and "stopFaceDrive(" in taken[:600] and "break;" in taken[:700]
    failed = loop[loop.index("} catch (Exception e) {"):loop.index("} finally {")]
    assert 'request("DELETE", CURRENT_ACTION, null);' in failed and "stopFaceDrive(" in failed
    fin = loop[loop.index("} finally {"):]
    assert "link.stop(taken);" in fin and "faceVelRunning.set(false);" in fin
    assert "ui.post(this::startFaceVelocity);" in fin, "a later arming that found this loop running gets its own"
    # a stale scan is no scan; the scan and its time are ONE object (review 30 Nov)
    front = method(src, "private FaceScan faceFrontScan()")
    assert "FaceScan front = faceFront;" in front and "FACE_SCAN_STALE_MS" in front and "return null;" in front
    assert "FACE_SCAN_STALE_MS = 600L;" in src
    scan = method(src, "private FaceScan scanFrontPoints(long asked)")
    assert "return new FaceScan(xs, ys, k, asked);" in scan and "Math.cos(angle)" in scan and "Math.sin(angle)" in scan
    # no stick value from before an arming or a stop drives her (review 30 Nov, the one that mattered)
    arm = method(src, "private void startFaceDrive()")
    assert arm.index("lastX = 0f;") < arm.index("faceDrive = true;") and "lastY = 0f;" in arm
    for stop in ("private void stopFaceDrive(String reason, boolean endMotion)", "private void stopAndDisarm(String reason, boolean explicit, boolean deleteNow)",
                 "private void stopFromWorker(String reason)"):
        body = method(src, stop)
        assert "lastX = 0f;" in body and "lastY = 0f;" in body, stop
    # a stop while she was moving ends the base's action too (an automatic stop found no SDK for its cancel)
    sfd = method(src, "private void stopFaceDrive(String reason, boolean endMotion)")
    assert "final boolean wasMoving = endMotion && was" in sfd and 'request("DELETE", CURRENT_ACTION, null);' in sfd
    # ...by the last command the board TOOK, not the 'moving' mark set before the first push's takeover (review round 3)
    assert "faceDriveLastSent < FACE_DRIVE_STILL_MS" in sfd and "faceDriveLastPulse" not in sfd
    assert "if (sent != BoardVelocity.Sent.TAKEN) faceDriveLastSent = SystemClock.elapsedRealtime();" in loop
    assert sfd.index('request("DELETE", CURRENT_ACTION, null);') < sfd.index("disconnectSdk();")
    # this app's own walk ends the drive; another driver's action is taken over (DELETE), never shared
    assert "&& !appWalking();" in live
    assert 'stopFaceDrive("หุ่นเริ่มเดินเอง' in loop
    assert "new BoardVelocity(SDK_HOST, SDK_PORT, FACE_VEL_TIMEOUT_MS, SystemClock::elapsedRealtime," in loop
    preempt = loop[loop.index("SystemClock::elapsedRealtime,"):loop.index("double vx = 0.0")]
    assert 'request("DELETE", CURRENT_ACTION, null);' in preempt
    # the app going away ends the thread
    assert "faceVelIo.shutdownNow();" in src
    # the tick under the board's watchdog second
    assert "FACE_VEL_TICK_MS = 100L;" in src

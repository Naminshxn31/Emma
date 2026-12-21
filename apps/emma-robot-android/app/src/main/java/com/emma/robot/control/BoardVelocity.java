package com.emma.robot.control;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * The navigation board's velocity control over its SDK port (1445): a forward speed and a turn rate together, which is what
 * a smooth curve is made of (owner 30 Nov 21:10 on the gamepad's drive: "เวลาโค้งเหมือนจะต้องหยุดก่อนค่อยโค้ง" -- the vendor
 * SDK's moveBy is one direction at a time, and that SDK has no velocity call: javap of aoborobotsdk-v2.1.2 shows moveBy /
 * rotate / rotateTo only).
 *
 * The protocol is app/slamware_sdk.py's, found 6 Oct by reading RoboStudio's own library and run on this robot by every
 * card-1 walk since (scripts/board_walk.py): one JSON object per message, {"args", "command", "request_id"}, each ended by
 * \r\n\r\n, replies echoing request_id with a "result".
 * - `velocitycontrol` takes the bare STRING "not_monitored" and answers {"id": n, "action_type": 12, "code": 1}.
 * - `setvelocity` takes {"id", "vx", "vy": 0, "omega"} -- numbers as numbers -- and answers codestr "done".
 * - the board's watchdog: ~1 s without a send the wheels stop, ~1.5 s and the action is gone. Longer than RENEW_AFTER_MS
 *   since the last good send, the action is taken up again (velocitycontrol hands back the live one) with a zero, and the
 *   caller eases up from standstill -- never a send into an id the watchdog may have ended (6 Oct: it answers "done" and
 *   quietly starts a NEW action under a new id).
 * - a send to an id that is no longer current answers "operation_fail": a person took the base (B, the robot's own screen
 *   -- their DELETE). Reported as TAKEN and NOT taken back: the caller stops (VelocitySession's "taken").
 * A second client beside the vendor SDK's connection answers (read on the robot 30 Nov, `getcurrentaction`, with the
 * gamepad's drive armed).
 * - `velocitycontrol` HANDS BACK a live velocity action -- also one another driver owns (card 1's walks, the phone's
 *   drive pad, this app's own walk). Joined, both would send to one id, both hear "done", and the base would follow
 *   whichever came last (review 30 Nov). So before taking up any action that is not the one this link last held, the
 *   board's current action is read (`getcurrentaction`), and a live one is ended through `Preempt` (the REST DELETE:
 *   its driver then hears operation_fail and stops -- board_walk's "taken", as moveBy's takeover always did) and waited
 *   out; still live after PREEMPT_WAIT_MS = an IOException, nothing sent.
 *
 * Not Android: plain sockets and its own small JSON reader (org.json is the platform's -- a stub off the device), so it
 * is tested on the PC against a fake board (tests/test_face_drive_velocity.py). One thread uses an instance.
 */
final class BoardVelocity {
    interface Clock {
        long millis();
    }

    /** Ends the board's current action another driver holds (MainActivity: the REST DELETE of it). */
    interface Preempt {
        void cancel() throws IOException;
    }

    enum Sent { SENT, RENEWED, TAKEN }

    static final String FLAG = "not_monitored";
    static final long RENEW_AFTER_MS = 1000L;
    static final long PREEMPT_WAIT_MS = 2500L;
    static final long PREEMPT_AGAIN_MS = 600L;
    static final int PREEMPT_TRIES = 4;
    private static final byte[] TERMINATOR = {'\r', '\n', '\r', '\n'};

    private final String host;
    private final int port;
    private final int timeoutMs;
    private final Clock clock;
    private final Preempt preempt;
    /** The action this link last held (kept across a stale id): a live one with this id is ours to take up. */
    private long heldId = -1L;
    int preempted = 0;
    private Socket socket;
    private InputStream in;
    private OutputStream out;
    private byte[] pending = new byte[0];
    private int requestId = 0;
    private long actionId = -1L;
    private long lastOkAt = 0L;
    int renewals = 0;

    BoardVelocity(String host, int port, int timeoutMs, Clock clock, Preempt preempt) {
        this.host = host;
        this.port = port;
        this.timeoutMs = timeoutMs;
        this.clock = clock;
        this.preempt = preempt;
    }

    long actionId() {
        return actionId;
    }

    /** One command: SENT as asked; RENEWED = the action was taken up again after a gap and THIS send was a zero (ease up
     *  from standstill); TAKEN = a person took the base -- nothing sent, nothing taken back. Throws when the board does not
     *  answer, refuses, or the link is gone. */
    Sent set(double vx, double omega) throws IOException {
        if (actionId < 0) open();
        if (clock.millis() - lastOkAt > RENEW_AFTER_MS) {
            renew();
            return Sent.RENEWED;
        }
        String answer = send(vx, omega);
        if ("done".equals(answer)) {
            lastOkAt = clock.millis();
            return Sent.SENT;
        }
        if ("operation_fail".equals(answer)) return Sent.TAKEN;
        throw new IOException("setvelocity refused: " + answer);
    }

    /** The wheels to zero and the link closed. A base a person took is left alone (their stop, their next action); an id
     *  that went stale is taken up again for its zero (the watchdog may have revived it under a new one). Idle past the
     *  watchdog's second (the last send was this loop's zero, or the watchdog's stop): nothing sent -- a zero into an
     *  ended id would only start a new action that lingers (review 30 Nov). Never throws. */
    void stop(boolean taken) {
        try {
            if (actionId >= 0 && !taken && socket != null && clock.millis() - lastOkAt <= RENEW_AFTER_MS) {
                String answer = send(0.0, 0.0);
                if (!"done".equals(answer) && !"operation_fail".equals(answer)) renew();
            }
        } catch (Exception ignored) {
            // the board's watchdog stops the wheels ~1 s after the last send; the caller's DELETE is the other way
        } finally {
            close();
        }
    }

    void close() {
        Socket s = socket;
        socket = null;
        in = null;
        out = null;
        actionId = -1L;
        pending = new byte[0];
        if (s == null) return;
        try {
            s.close();
        } catch (IOException ignored) {
            // closing
        }
    }

    private void open() throws IOException {
        if (socket == null) {
            Socket s = new Socket();
            try {
                s.connect(new InetSocketAddress(host, port), timeoutMs);
                s.setSoTimeout(timeoutMs);
                s.setTcpNoDelay(true);
            } catch (IOException e) {
                try {
                    s.close();
                } catch (IOException ignored) {
                    // closing
                }
                throw e;
            }
            socket = s;
            in = s.getInputStream();
            out = s.getOutputStream();
            pending = new byte[0];
        }
        takeOver();
        stillWanted();                                  // (a stop during the takeover's wait: no action of ours at all)
        Map<String, Object> result = call("velocitycontrol", "\"" + FLAG + "\"");
        long id = number(result.get("id"));
        if (number(result.get("code")) != 1L || id <= 0) {
            throw new IOException("velocitycontrol refused: " + result);
        }
        actionId = id;
        heldId = id;
        lastOkAt = clock.millis();
    }

    /** The base stayed another driver's: taking it over did not end its action in time. */
    static final class BaseBusyException extends IOException {
        BaseBusyException(String message) {
            super(message);
        }
    }

    /** The caller stopped wanting the base while this link was still taking it (a stop during the takeover's wait):
     *  nothing more was sent. Not a fault -- the stop path that caused it does the rest. */
    static final class StoppedException extends IOException {
        StoppedException() {
            super("stopped while taking the base");
        }
    }

    /** Asked before velocitycontrol and through the takeover's wait: false = the drive was stopped meanwhile. */
    interface Wanted {
        boolean still();
    }

    private Wanted wanted = () -> true;

    /** What says the drive is still on (MainActivity: its loop's own liveness). */
    void wantedWhile(Wanted w) {
        wanted = w == null ? () -> true : w;
    }

    private void stillWanted() throws StoppedException {
        if (!wanted.still()) throw new StoppedException();
    }

    /**
     * A live action that is not the one this link last held is another driver's: ended (Preempt) and waited out before
     * velocitycontrol could hand it back to be shared. None, or our own = nothing to do.
     * The driver ended is usually a VelocitySession (a card's walk, the phone's pad): on its operation_fail it takes a NEW
     * action up with a zero, then lets it lapse -- that one lives until the board's watchdog (~1.5 s), and it is not ours
     * either (review round 2: one cancel and a 1 s wait failed whenever its renew landed first). So a new live id is
     * cancelled again (at most PREEMPT_TRIES), and an id that stays is cancelled again every PREEMPT_AGAIN_MS; past
     * PREEMPT_WAIT_MS = BaseBusyException, nothing of ours sent.
     */
    private void takeOver() throws IOException {
        long live = currentAction();
        if (live <= 0 || live == heldId) return;
        stillWanted();                                  // (stopped already: another driver's action is left alone)
        long cancelled = live;
        preempt.cancel();
        preempted++;
        int tries = 1;
        long lastCancel = System.nanoTime();
        long waitStarted = System.nanoTime();
        while (true) {
            stillWanted();
            live = currentAction();
            if (live <= 0) return;
            long now = System.nanoTime();
            if (now - waitStarted > PREEMPT_WAIT_MS * 1_000_000L) {
                throw new BaseBusyException("the base is still running another action (" + live + ")");
            }
            if (tries < PREEMPT_TRIES && (live != cancelled || now - lastCancel > PREEMPT_AGAIN_MS * 1_000_000L)) {
                cancelled = live;
                preempt.cancel();
                preempted++;
                tries++;
                lastCancel = now;
            }
            try {
                Thread.sleep(50L);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IOException("interrupted taking the base over");
            }
        }
    }

    /** The board's current action id, 0 = none (`getcurrentaction` with no type or id). */
    private long currentAction() throws IOException {
        Map<String, Object> now = call("getcurrentaction", "{}");
        long id = number(now.get("id"));
        long type = number(now.get("action_type"));
        return (id > 0 && type > 0) ? id : 0L;
    }

    private void renew() throws IOException {
        open();
        String answer = send(0.0, 0.0);
        if (!"done".equals(answer)) throw new IOException("setvelocity refused after taking the action up: " + answer);
        lastOkAt = clock.millis();
        renewals++;
    }

    private String send(double vx, double omega) throws IOException {
        // numbers as numbers, with a point: the board refuses strings (6 Oct), and Python's json -- what it has run
        // against -- always writes a float with one
        String args = String.format(Locale.US, "{\"id\": %d, \"vx\": %.4f, \"vy\": 0.0, \"omega\": %.4f}",
                actionId, vx, omega);
        Map<String, Object> result = call("setvelocity", args);
        Object said = result.get("codestr");
        return said == null ? String.valueOf(result) : String.valueOf(said);
    }

    private Map<String, Object> call(String command, String argsJson) throws IOException {
        if (out == null || in == null) throw new IOException("the SDK link is closed");
        int rid = ++requestId;
        // one write, terminator included (the proven client's one sendall: no reliance on the board joining segments)
        String message = "{\"args\": " + argsJson + ", \"command\": \"" + command + "\", \"request_id\": " + rid
                + "}\r\n\r\n";
        out.write(message.getBytes(StandardCharsets.UTF_8));
        out.flush();
        long deadline = System.nanoTime() + timeoutMs * 1_000_000L;
        byte[] chunk = new byte[4096];
        while (true) {
            int end;
            while ((end = indexOf(pending, TERMINATOR)) >= 0) {
                String raw = new String(pending, 0, end, StandardCharsets.UTF_8);
                pending = Arrays.copyOfRange(pending, end + TERMINATOR.length, pending.length);
                Object doc;
                try {
                    doc = MiniJson.parse(raw);
                } catch (IllegalArgumentException e) {
                    continue;                           // not a message of ours
                }
                if (!(doc instanceof Map)) continue;
                Map<?, ?> map = (Map<?, ?>) doc;
                if (number(map.get("request_id")) != rid) continue;   // a late answer to an earlier request
                Object result = map.get("result");
                Map<String, Object> got = new HashMap<>();
                if (result instanceof Map) {
                    for (Map.Entry<?, ?> e : ((Map<?, ?>) result).entrySet()) got.put(String.valueOf(e.getKey()), e.getValue());
                } else {
                    got.put("value", result);
                }
                return got;
            }
            if (System.nanoTime() > deadline) throw new SocketTimeoutException("no answer to " + command);
            int n;
            try {
                n = in.read(chunk);
            } catch (SocketTimeoutException e) {
                throw new SocketTimeoutException("no answer to " + command);
            }
            if (n < 0) throw new IOException("the board closed the SDK link during " + command);
            byte[] grown = Arrays.copyOf(pending, pending.length + n);
            System.arraycopy(chunk, 0, grown, pending.length, n);
            pending = grown;
        }
    }

    private static int indexOf(byte[] data, byte[] needle) {
        outer:
        for (int i = 0; i + needle.length <= data.length; i++) {
            for (int j = 0; j < needle.length; j++) {
                if (data[i + j] != needle[j]) continue outer;
            }
            return i;
        }
        return -1;
    }

    private static long number(Object value) {
        if (value instanceof Number) {
            double d = ((Number) value).doubleValue();
            if (d == Math.rint(d)) return (long) d;
        }
        return Long.MIN_VALUE;
    }

    /** The board's replies, read: objects, arrays, strings, numbers, true/false/null -- nothing else. */
    static final class MiniJson {
        private final String s;
        private int i = 0;

        private MiniJson(String s) {
            this.s = s;
        }

        static Object parse(String text) {
            MiniJson p = new MiniJson(text);
            p.space();
            Object value = p.value();
            p.space();
            if (p.i != p.s.length()) throw new IllegalArgumentException("trailing characters at " + p.i);
            return value;
        }

        private Object value() {
            if (i >= s.length()) throw new IllegalArgumentException("unexpected end");
            char c = s.charAt(i);
            if (c == '{') return object();
            if (c == '[') return array();
            if (c == '"') return string();
            if (s.startsWith("true", i)) { i += 4; return Boolean.TRUE; }
            if (s.startsWith("false", i)) { i += 5; return Boolean.FALSE; }
            if (s.startsWith("null", i)) { i += 4; return null; }
            return number();
        }

        private Map<String, Object> object() {
            Map<String, Object> map = new HashMap<>();
            i++;
            space();
            if (peek('}')) { i++; return map; }
            while (true) {
                space();
                String key = string();
                space();
                expect(':');
                space();
                map.put(key, value());
                space();
                if (peek(',')) { i++; continue; }
                expect('}');
                return map;
            }
        }

        private List<Object> array() {
            List<Object> list = new ArrayList<>();
            i++;
            space();
            if (peek(']')) { i++; return list; }
            while (true) {
                space();
                list.add(value());
                space();
                if (peek(',')) { i++; continue; }
                expect(']');
                return list;
            }
        }

        private String string() {
            expect('"');
            StringBuilder b = new StringBuilder();
            while (true) {
                if (i >= s.length()) throw new IllegalArgumentException("unterminated string");
                char c = s.charAt(i++);
                if (c == '"') return b.toString();
                if (c != '\\') { b.append(c); continue; }
                if (i >= s.length()) throw new IllegalArgumentException("unterminated escape");
                char e = s.charAt(i++);
                switch (e) {
                    case '"': b.append('"'); break;
                    case '\\': b.append('\\'); break;
                    case '/': b.append('/'); break;
                    case 'b': b.append('\b'); break;
                    case 'f': b.append('\f'); break;
                    case 'n': b.append('\n'); break;
                    case 'r': b.append('\r'); break;
                    case 't': b.append('\t'); break;
                    case 'u':
                        if (i + 4 > s.length()) throw new IllegalArgumentException("short \\u escape");
                        b.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
                        i += 4;
                        break;
                    default: throw new IllegalArgumentException("bad escape \\" + e);
                }
            }
        }

        private Double number() {
            int start = i;
            while (i < s.length() && "+-0123456789.eE".indexOf(s.charAt(i)) >= 0) i++;
            if (start == i) throw new IllegalArgumentException("unexpected '" + s.charAt(i) + "' at " + i);
            try {
                return Double.valueOf(s.substring(start, i));
            } catch (NumberFormatException e) {
                throw new IllegalArgumentException("bad number at " + start);
            }
        }

        private void space() {
            while (i < s.length() && Character.isWhitespace(s.charAt(i))) i++;
        }

        private boolean peek(char c) {
            return i < s.length() && s.charAt(i) == c;
        }

        private void expect(char c) {
            if (!peek(c)) throw new IllegalArgumentException("expected '" + c + "' at " + i);
            i++;
        }
    }
}

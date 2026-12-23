package com.emma.robot.control;

/** The speaker's media volume by a guest's words (speaker_volume, 22 Dec 2026). Robot 22 Dec 14:46: a guest said
 *  "громкость маленькая" (the volume is low) and Emma could only promise to speak up -- her voice has no knob, the
 *  robot's STREAM_MUSIC has (it was 6 of 15). The SERVER picks the step from a closed set; these numbers decide the
 *  level, here, so no level ever arrives from the page. Pure (no Android), so the tests run it off the robot. */
final class VolumeRules {
    private VolumeRules() {}

    /** One step: about 15% of the speaker's range, never less than one notch (2 of 15). */
    static int step(int max) {
        return Math.max(1, Math.round(max * 0.15f));
    }

    /** The lowest a guest's words may take it: a fifth of the range, never 0 -- a robot nobody can hear is a broken
     *  robot to the room (MainActivity.appVolumeLevel's rule). */
    static int floor(int max) {
        return Math.max(1, Math.min(max, Math.round(max * 0.2f)));
    }

    /** How long after the last voice change the app itself puts the level back (MainActivity.volumeBack). The page
     *  does it when its call ends; this is for when the page cannot -- a reload, a renderer that died, the PIN lock,
     *  or a call that never ends in a busy lobby (review 22 Dec). Every voice change starts it again. */
    static final long BACK_AFTER_MS = 10 * 60 * 1000L;

    /** Put the level back to `base` now? Only when there is a base and the level is still the one the guest's words
     *  set (`voiceLevel`): a level somebody changed since -- the robot's buttons, staff -- is theirs, never undone. */
    static boolean putBack(int base, int voiceLevel, int now) {
        return base >= 1 && voiceLevel >= 0 && now == voiceLevel && now != base;
    }

    /** The level `kind` asks for from `now`, or -1 for an unknown kind / no speaker. "up"/"down" one step, "max" the
     *  top -- held in [floor, max]; "down" from at or below the floor stays where it is (never raises it). "set" puts
     *  back the level a call started with (the page, when the call ends): [1, max], so a level staff set below the
     *  floor by hand comes back as it was. */
    static int target(String kind, int now, int max, int level) {
        if (max <= 0 || kind == null) return -1;
        int lo = floor(max);
        switch (kind) {
            case "up":
                return Math.max(lo, Math.min(max, now + step(max)));
            case "down":
                if (now <= lo) return now;
                return Math.max(lo, Math.min(max, now - step(max)));
            case "max":
                return max;
            case "set":
                if (level < 1) return -1;
                return Math.min(max, level);
            default:
                return -1;
        }
    }
}

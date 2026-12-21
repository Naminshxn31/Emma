package com.emma.robot.control;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;

/**
 * Opens the app after Android boots -- the sales and event builds, never the ceremony:
 * declared in src/sales/AndroidManifest.xml (the plain build, owner 3 Dec 2026: the
 * floor-1 lobby's daily app) and src/event/AndroidManifest.xml (-PemmaApp=event), the
 * overlays build.gradle picks; src/main and src/ceremony do not declare it. The command
 * names this package (getPackageName), so one class starts whichever app it is in.
 *
 * 4 Nov 2026: Android power-cycled itself three times (pstore: RK806 ON=0x20,
 * OFF=0x02, reason none = cut at the PMIC; cause unknown). The nav board survives,
 * the app does not reopen, and with no app there is no server (ServerLauncher
 * starts it), no Emma and no staff page -- at the launch event, with nobody holding
 * an adb cable. The server notices the interrupted walk when it comes back
 * (app/event_walk.py recover).
 *
 * Android 15 blocks an activity start from a receiver in the background, so this
 * goes through su, the way every other shell of this app does (RootShell): a root
 * `am start` is not a background app. Off a thread: su can wedge (review2 #25), and
 * goAsync keeps the process for the few tries.
 *
 * Android sends no BOOT_COMPLETED to a force-stopped package until something opens it
 * again (27 Nov: the ceremony app had force-stopped Emma Event, the robot rebooted, and
 * no app came up). Every Emma build force-stops the other two before it takes the arm
 * or the base (MainActivity.stopConflictingVendorApp), so the sales app stays shut after
 * a reboot once Emma Event or Emma Ceremony has run, until it is opened by hand. And with
 * both the sales and the event app installed, only one may keep this receiver enabled
 * (pm disable on the robot), or both start at boot and each force-stops the other.
 */
public final class BootReceiver extends BroadcastReceiver {
    private static final String TAG = "EmmaBoot";
    /** su and the window manager may not be ready the moment the boot broadcast goes. */
    private static final int TRIES = 6;
    private static final long TRY_EVERY_MS = 5000L;

    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null || !Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) {
            return;
        }
        final PendingResult pending = goAsync();
        final String command = "am start -n " + context.getPackageName() + "/" + MainActivity.class.getName();
        new Thread(() -> {
            try {
                for (int i = 0; i < TRIES; i++) {
                    try {
                        RootShell.Result r = RootShell.run(command, RootShell.TIMEOUT_MS);
                        Log.i(TAG, "am start after boot, try " + (i + 1) + ": exit " + r.exit);
                        if (r.exit == 0) {
                            return;
                        }
                    } catch (Exception e) {
                        Log.w(TAG, "am start after boot failed: " + e);
                    }
                    Thread.sleep(TRY_EVERY_MS);
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            } finally {
                pending.finish();
            }
        }, "emma-boot").start();
    }
}

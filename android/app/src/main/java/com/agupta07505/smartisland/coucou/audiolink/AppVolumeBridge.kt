/*
 * Coucou for Android — part of this SmartIsland fork (GNU GPL v3).
 */

package com.agupta07505.smartisland.coucou.audiolink

import android.app.BroadcastOptions
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log

/**
 * Sets Mochy's own volume on this phone when the laptop asks (frame 8). Mochy (the fork with the receiver in its
 * playback service) does the work itself, so nothing here needs Shizuku or adb. Mochy accepts the order only from
 * this app, which is why the broadcast shares its identity (Android 14 and later: that is also why older phones never
 * say they can do it). Orders for any other app are ignored on purpose: only Mochy follows the deck.
 */
object AppVolumeBridge {
    private const val TAG = "AppVolumeBridge"
    const val MOCHY = "com.mochyy.mochymusic.fast"
    private const val ACTION = "com.mochyy.mochymusic.SET_VOLUME"

    /** True when the order can be carried out here: Android 14+ and Mochy installed. */
    fun available(context: Context): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.UPSIDE_DOWN_CAKE) return false
        return try {
            context.packageManager.getPackageInfo(MOCHY, 0)
            true
        } catch (_: PackageManager.NameNotFoundException) {
            false
        }
    }

    fun set(context: Context, pkg: String, percent: Int) {
        if (pkg != MOCHY || !available(context)) return
        val intent = Intent(ACTION).setPackage(MOCHY).putExtra("volume", percent)
        val options = BroadcastOptions.makeBasic().setShareIdentityEnabled(true).toBundle()
        runCatching { context.sendBroadcast(intent, null, options) }
            .onFailure { Log.d(TAG, "could not send Mochy's volume: $it") }
    }
}

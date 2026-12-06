/*
 * Coucou for Android — part of this SmartIsland fork (GNU GPL v3).
 */

package com.agupta07505.smartisland.coucou.audiolink

import android.app.BroadcastOptions
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log

/**
 * Sets one app's volume on this phone when the laptop asks (frame 8). The work is done by the Coucou fork of Volume
 * Manager (`moe.chensi.volume.coucou`), which runs through Shizuku; this only hands it the order. It accepts the order
 * only from this app, which is why the broadcast shares its identity (Android 14 and later: that is also why older
 * phones never say they can do it).
 */
object AppVolumeBridge {
    private const val TAG = "AppVolumeBridge"
    const val MANAGER = "moe.chensi.volume.coucou"
    private const val RECEIVER = "moe.chensi.volume.ControlReceiver"
    private const val ACTION = "moe.chensi.volume.SET_APP_VOLUME"

    /** True when the order can be carried out here: Android 14+ and the fork installed. */
    fun available(context: Context): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.UPSIDE_DOWN_CAKE) return false
        return try {
            context.packageManager.getPackageInfo(MANAGER, 0)
            true
        } catch (_: PackageManager.NameNotFoundException) {
            false
        }
    }

    fun set(context: Context, pkg: String, percent: Int) {
        if (!available(context)) return
        val intent = Intent(ACTION)
            .setComponent(ComponentName(MANAGER, RECEIVER))
            .putExtra("pkg", pkg)
            .putExtra("volume", percent)
        val options = BroadcastOptions.makeBasic().setShareIdentityEnabled(true).toBundle()
        runCatching { context.sendBroadcast(intent, null, options) }
            .onFailure { Log.d(TAG, "could not send the volume of $pkg: $it") }
    }
}

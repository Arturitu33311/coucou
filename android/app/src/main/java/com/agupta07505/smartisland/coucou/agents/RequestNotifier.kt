/*
 * Coucou for Android — part of this SmartIsland fork (GNU GPL v3).
 */

package com.agupta07505.smartisland.coucou.agents

import android.app.KeyguardManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow

/**
 * Jinx's permission requests as system notifications. The island only draws on a lit, unlocked screen, and Jinx can ask at any
 * hour: with the phone locked or the screen off the request would otherwise go unseen until it expired.
 *
 * It never carries the command (only the kind of action, "recursive delete"): what is being allowed is read in the island
 * sheet, after unlocking, whatever the lock screen is set to show. While the phone is in use the island is enough, so none is posted.
 */
object RequestNotifier {
    private const val CHANNEL = "jinx_requests"
    private const val TAG = "jinx-request"

    /** [asleep]: the screen is off or the keyguard is up (what [phoneAsleep] answers; a parameter so it can be tested). */
    fun wanted(p: Pending, asleep: Boolean) = p.agent == "hermes" && !p.isQuestion && asleep

    fun phoneAsleep(context: Context): Boolean =
        context.getSystemService(KeyguardManager::class.java)?.isKeyguardLocked == true ||
            context.getSystemService(PowerManager::class.java)?.isInteractive == false

    /** The requests that get a notification now: Jinx's, not notified yet, with the phone asleep. */
    fun toPost(pending: List<Pending>, notified: Set<String>, asleep: Boolean): List<Pending> =
        pending.filter { it.id !in notified && wanted(it, asleep) }

    /**
     * Posts the ones due, takes down the ones that are over. [before]: the ids that have a notification; returns the same
     * for now. One seen while the phone was in use is not in it, so it is posted if the screen goes off while it waits.
     */
    fun sync(context: Context, pending: List<Pending>, before: Set<String>): Set<String> {
        val nm = context.getSystemService(NotificationManager::class.java) ?: return before
        val ids = pending.filter { it.agent == "hermes" && !it.isQuestion }.map { it.id }.toSet()
        for (gone in before - ids) nm.cancel(TAG, gone.hashCode())
        val fresh = toPost(pending, before, phoneAsleep(context))
        val now = before.intersect(ids) + fresh.map { it.id }
        if (fresh.isEmpty()) return now
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, "Jinx's permission requests", NotificationManager.IMPORTANCE_HIGH).apply {
                lockscreenVisibility = android.app.Notification.VISIBILITY_PRIVATE
                enableVibration(true)
            },
        )
        val launch = context.packageManager.getLaunchIntentForPackage(context.packageName)
        val open = launch?.let { PendingIntent.getActivity(context, 0, it, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT) }
        for (p in fresh) {
            val kind = p.tool.ifBlank { "a command" }
            val publicVersion = NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(android.R.drawable.ic_dialog_alert)
                .setContentTitle("Jinx needs your OK")
                .setContentText("Unlock to see the request")
                .build()
            val b = NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(android.R.drawable.ic_dialog_alert)
                .setContentTitle("Jinx needs your OK")
                .setContentText(kind)
                .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
                .setPublicVersion(publicVersion)
                .setCategory(NotificationCompat.CATEGORY_MESSAGE)
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setAutoCancel(true)
                .setOnlyAlertOnce(true)
                .setTimeoutAfter((p.timeoutS + AgentModel.PENDING_GRACE_S) * 1000L)
            open?.let { b.setContentIntent(it) }
            try {
                nm.notify(TAG, p.id.hashCode(), b.build())
            } catch (_: SecurityException) {
                // Notifications are not allowed on this phone: the island still shows the request.
            }
        }
        return now
    }

    /** Emits at once and again each time the screen goes off: [sync] has to be asked again then. */
    fun screenOffs(context: Context): Flow<Unit> = callbackFlow {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(c: Context, i: Intent) { trySend(Unit) }
        }
        ContextCompat.registerReceiver(context, receiver, IntentFilter(Intent.ACTION_SCREEN_OFF), ContextCompat.RECEIVER_NOT_EXPORTED)
        trySend(Unit)
        awaitClose { context.unregisterReceiver(receiver) }
    }
}

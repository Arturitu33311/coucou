/*
 * Coucou for Android — part of this SmartIsland fork (GNU GPL v3).
 */

package com.agupta07505.smartisland.coucou.assist.wake

import android.content.Context

/** Whether "hey Jinx" is on. Off until Alan turns it on: it keeps the microphone open for the phrase. */
object WakeSettings {
    private const val FILE = "hey_jinx"
    private const val KEY = "enabled"

    fun enabled(context: Context): Boolean = context.getSharedPreferences(FILE, Context.MODE_PRIVATE).getBoolean(KEY, false)

    fun set(context: Context, on: Boolean) {
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putBoolean(KEY, on).apply()
        WakeService.apply(context)
    }
}

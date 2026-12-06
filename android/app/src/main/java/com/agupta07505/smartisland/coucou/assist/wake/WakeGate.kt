/*
 * Coucou for Android — part of this SmartIsland fork (GNU GPL v3).
 */

package com.agupta07505.smartisland.coucou.assist.wake

/**
 * When the phone listens for "hey Jinx". Listening costs battery, so it is only done when nobody else is
 * going to answer: the computer, when it is on and has Mochi's presence, runs "OK Coucou" itself.
 */
object WakeGate {
    data class State(
        val enabled: Boolean,
        /** The laptop has the presence (its screen is on and it is the one being used). */
        val pcHasPresence: Boolean,
        /** A call is going on. */
        val inCall: Boolean,
        /** Another app is recording (a clip, a note, a recognizer): the microphone is theirs. */
        val micTaken: Boolean,
        /** Jinx's own sheet is open: it listens by itself. */
        val sheetOpen: Boolean,
    )

    fun shouldListen(s: State): Boolean = s.enabled && !s.pcHasPresence && !s.inCall && !s.micTaken && !s.sheetOpen
}

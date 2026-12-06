/*
 * Coucou for Android — part of this SmartIsland fork (GNU GPL v3).
 */

package com.agupta07505.smartisland.coucou.assist.wake

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import kotlin.math.PI
import kotlin.math.sin

/**
 * The sound that says "I heard you" without looking at the phone: two short rising notes, soft, at the notification
 * media volume, so it is heard even with the phone on vibrate (the system and notification volumes are muted there). Generated here, nothing to ship. It plays before Jinx opens, so the
 * microphone that follows does not catch it.
 */
object WakeChime {
    private const val RATE = 44_100
    private val NOTES = listOf(659.25 to 90, 880.0 to 120) // E5 then A5, milliseconds

    /** The chime as 16-bit samples: each note fades in and out so it does not click. */
    fun samples(): ShortArray {
        val out = ArrayList<Short>()
        for ((freq, ms) in NOTES) {
            val n = RATE * ms / 1000
            val fade = (RATE * 0.012).toInt()
            for (i in 0 until n) {
                val env = minOf(1.0, i / fade.toDouble(), (n - i) / fade.toDouble())
                val s = sin(2 * PI * freq * i / RATE) * 0.35 * env
                out.add((s * Short.MAX_VALUE).toInt().toShort())
            }
        }
        return out.toShortArray()
    }

    val durationMs: Long = NOTES.sumOf { it.second }.toLong()

    /** Plays it and returns when it ended (call from a background thread). A failure is silent: the chime is a courtesy. */
    fun play(context: Context) {
        runCatching {
            val data = samples()
            val track = AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ASSISTANT)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build(),
                )
                .setAudioFormat(
                    AudioFormat.Builder().setSampleRate(RATE).setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build(),
                )
                .setBufferSizeInBytes(data.size * 2)
                .setTransferMode(AudioTrack.MODE_STATIC)
                .build()
            track.write(data, 0, data.size)
            vibrate(context)
            track.play()
            Thread.sleep(durationMs + 40)
            track.release()
        }
    }

    private fun vibrate(context: Context) {
        runCatching {
            val v = context.getSystemService(Vibrator::class.java) ?: return
            if (Build.VERSION.SDK_INT >= 26) v.vibrate(VibrationEffect.createOneShot(35, VibrationEffect.DEFAULT_AMPLITUDE))
        }
    }
}

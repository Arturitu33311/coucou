/*
 * Coucou for Android — part of this SmartIsland fork (GNU GPL v3).
 */

package com.agupta07505.smartisland.coucou.assist.wake

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioRecordingConfiguration
import android.media.MediaRecorder
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.agupta07505.smartisland.R
import com.agupta07505.smartisland.coucou.assist.JinxSheetActivity
import com.agupta07505.smartisland.coucou.assist.JinxVoiceInteractionService
import com.agupta07505.smartisland.coucou.presence.DeviceActivity
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch

/**
 * "Hey Jinx": listens for the phrase while nobody else will answer (see [WakeGate]) and opens Jinx already
 * listening. The sound is read in memory by [WakeEngine] and thrown away; the microphone is let go of whenever
 * the gate closes (the laptop has the presence, a call, another app recording, Jinx's own screen open).
 */
class WakeService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var thread: Thread? = null
    @Volatile private var listening = false
    @Volatile private var stopRequested = false
    private var presence: Job? = null
    private var audio: AudioManager? = null
    private var recCallback: AudioManager.AudioRecordingCallback? = null
    @Volatile private var micTaken = false
    @Volatile private var ownSession = -1
    @Volatile private var pcHasPresence = false
    @Volatile private var lastHit = 0L

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java)
            .createNotificationChannel(NotificationChannel(CHANNEL, "Hey Jinx", NotificationManager.IMPORTANCE_MIN))
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP || !WakeSettings.enabled(this)) {
            stopSelf()
            return START_NOT_STICKY
        }
        // a microphone foreground service without the mic permission throws and kills the whole app (and One UI then drops the live wallpapers)
        if (androidx.core.content.ContextCompat.checkSelfPermission(this, android.Manifest.permission.RECORD_AUDIO) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            stopSelf()
            return START_NOT_STICKY
        }
        val note = notification()
        if (Build.VERSION.SDK_INT >= 29) startForeground(NOTIFICATION_ID, note, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        else startForeground(NOTIFICATION_ID, note)
        if (thread == null) begin()
        return START_STICKY
    }

    private fun notification(): Notification = NotificationCompat.Builder(this, CHANNEL)
        .setSmallIcon(R.drawable.ic_stat_smart_island)
        .setContentTitle("Hey Jinx está activo")
        .setContentText("Escucha solo la frase; no guarda ni envía audio.")
        .setOngoing(true)
        .setPriority(NotificationCompat.PRIORITY_MIN)
        .setContentIntent(PendingIntent.getActivity(this, 0, Intent(this, JinxSheetActivity::class.java), PendingIntent.FLAG_IMMUTABLE))
        .build()

    private fun begin() {
        stopRequested = false
        val am = getSystemService(AudioManager::class.java).also { audio = it }
        val cb = object : AudioManager.AudioRecordingCallback() {
            override fun onRecordingConfigChanged(configs: MutableList<AudioRecordingConfiguration>) {
                micTaken = configs.any { it.clientAudioSessionId != ownSession }
            }
        }
        recCallback = cb
        am.registerAudioRecordingCallback(cb, null)
        presence = scope.launch { DeviceActivity.pcActive.collect { pcHasPresence = it } }
        thread = Thread({ loop() }, "hey-jinx").also { it.start() }
    }

    private fun state(): WakeGate.State {
        val mode = audio?.mode ?: AudioManager.MODE_NORMAL
        return WakeGate.State(
            enabled = WakeSettings.enabled(this),
            pcHasPresence = pcHasPresence,
            inCall = mode == AudioManager.MODE_IN_CALL || mode == AudioManager.MODE_IN_COMMUNICATION,
            micTaken = micTaken && !listening,
            sheetOpen = sheetShown,
        )
    }

    private fun loop() {
        val engine = try {
            WakeEngine(this)
        } catch (t: Throwable) {
            Log.w(TAG, "the keyword model could not be loaded", t)
            scope.launch { stopSelf() }
            return
        }
        val chunk = ShortArray(WakeEngine.SAMPLE_RATE / 10)
        var record: AudioRecord? = null
        var peak = 0
        var chunks = 0
        // Debug builds only: the last 4 s are kept in memory and saved when something loud was said, to tune the phrase
        // on the real voice. Never in a release build.
        val debugRing = if (com.agupta07505.smartisland.BuildConfig.DEBUG) ShortArray(WakeEngine.SAMPLE_RATE * 4) else null
        var ringAt = 0
        var saveAt = 0L
        var lastSave = 0L
        try {
            while (!stopRequested) {
                val should = WakeGate.shouldListen(state()) &&
                    ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
                if (!should) {
                    if (record != null) {
                        record.stop(); record.release(); record = null; listening = false; ownSession = -1
                        engine.clear()
                    }
                    Thread.sleep(IDLE_MS)
                    continue
                }
                if (record == null) {
                    record = open() ?: run { Thread.sleep(IDLE_MS); null }
                    if (record == null) continue
                    ownSession = record.audioSessionId
                    record.startRecording()
                    listening = true
                }
                val n = record.read(chunk, 0, chunk.size)
                if (n <= 0) { Thread.sleep(50); continue }
                // one line every 3 s with the loudest sample heard: tells "the phone hears me" from "it hears nothing"
                var chunkPeak = 0
                var diffSq = 0L
                for (i in 0 until n) {
                    chunkPeak = maxOf(chunkPeak, kotlin.math.abs(chunk[i].toInt()))
                    if (i > 0) { val d = chunk[i] - chunk[i - 1]; diffSq += d * d }
                }
                peak = maxOf(peak, chunkPeak)
                // energy above the rumble (the first difference is a high-pass): voice, not handling thumps
                val voiceRms = kotlin.math.sqrt(diffSq.toDouble() / n)
                if (debugRing != null) {
                    for (i in 0 until n) { debugRing[ringAt] = chunk[i]; ringAt = (ringAt + 1) % debugRing.size }
                    val now = System.currentTimeMillis()
                    if (voiceRms > 500 && chunkPeak < 32000 && saveAt == 0L && now - lastSave > 3500) saveAt = now + 1500
                    if (saveAt != 0L && now >= saveAt) {
                        saveAt = 0L; lastSave = now
                        saveDebug(debugRing, ringAt)
                    }
                }
                if (++chunks % 30 == 0) { Log.d(TAG, "listening, peak=$peak/32767 voice=${voiceRms.toInt()}"); peak = 0 }
                if (engine.feed(chunk, n) && System.currentTimeMillis() - lastHit > DEBOUNCE_MS) {
                    lastHit = System.currentTimeMillis()
                    // The recognizer that follows needs the microphone: let go of it first.
                    record.stop(); record.release(); record = null; listening = false; ownSession = -1
                    engine.clear()
                    Log.d(TAG, "heard \"hey Jinx\"")
                    WakeChime.play(this)
                    openJinx()
                }
            }
        } catch (_: InterruptedException) {
        } finally {
            runCatching { record?.stop() }
            runCatching { record?.release() }
            listening = false
            engine.close()
        }
    }

    /** Writes the ring (oldest sample first) as a WAV in the app's external files dir, for `adb pull`. Debug builds only. */
    private fun saveDebug(ring: ShortArray, at: Int) {
        runCatching {
            val dir = java.io.File(getExternalFilesDir(null), "wake-debug").apply { mkdirs() }
            val f = java.io.File(dir, "clip-${System.currentTimeMillis()}.wav")
            val pcm = java.nio.ByteBuffer.allocate(ring.size * 2).order(java.nio.ByteOrder.LITTLE_ENDIAN)
            for (i in ring.indices) pcm.putShort(ring[(at + i) % ring.size])
            val hdr = java.nio.ByteBuffer.allocate(44).order(java.nio.ByteOrder.LITTLE_ENDIAN)
            hdr.put("RIFF".toByteArray()).putInt(36 + pcm.capacity()).put("WAVEfmt ".toByteArray()).putInt(16)
                .putShort(1).putShort(1).putInt(WakeEngine.SAMPLE_RATE).putInt(WakeEngine.SAMPLE_RATE * 2).putShort(2).putShort(16)
                .put("data".toByteArray()).putInt(pcm.capacity())
            f.outputStream().use { it.write(hdr.array()); it.write(pcm.array()) }
            Log.d(TAG, "saved ${f.name}")
        }
    }

    @Suppress("MissingPermission")
    private fun open(): AudioRecord? {
        val min = AudioRecord.getMinBufferSize(WakeEngine.SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (min <= 0) return null
        val r = AudioRecord(
            MediaRecorder.AudioSource.VOICE_RECOGNITION, WakeEngine.SAMPLE_RATE,
            AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, min * 4,
        )
        if (r.state != AudioRecord.STATE_INITIALIZED) { r.release(); return null }
        return r
    }

    private fun openJinx() {
        // The system-bound assistant can open its session from the background; the sheet opens listening.
        val vis = JinxVoiceInteractionService.instance
        if (vis != null) {
            runCatching { vis.showSession(Bundle().apply { putBoolean(JinxSheetActivity.EXTRA_LISTEN, true) }, 0) }
                .onSuccess { return }
        }
        runCatching {
            startActivity(
                Intent(this, JinxSheetActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    .putExtra(JinxSheetActivity.EXTRA_LISTEN, true),
            )
        }.onFailure { Log.w(TAG, "could not open Jinx", it) }
    }

    override fun onDestroy() {
        stopRequested = true
        thread?.interrupt()
        thread = null
        recCallback?.let { audio?.unregisterAudioRecordingCallback(it) }
        presence?.cancel()
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        private const val TAG = "HeyJinx"
        private const val CHANNEL = "hey_jinx"
        private const val NOTIFICATION_ID = 4417
        private const val ACTION_STOP = "com.agupta07505.smartisland.coucou.assist.wake.STOP"
        private const val IDLE_MS = 1500L
        private const val DEBOUNCE_MS = 3000L

        @Volatile private var sheetShown = false

        /** Jinx's own screen is open (it listens by itself) or closed (listening for the phrase can resume). */
        fun sheetOpen(context: Context, open: Boolean) {
            sheetShown = open
        }

        /** Starts or stops the service to match the setting. A microphone service can only be started while the app is visible. */
        fun apply(context: Context) {
            val app = context.applicationContext
            if (WakeSettings.enabled(app)) {
                runCatching { ContextCompat.startForegroundService(app, Intent(app, WakeService::class.java)) }
                    .onFailure { Log.w(TAG, "could not start (the app is not visible?)", it) }
            } else {
                app.stopService(Intent(app, WakeService::class.java))
            }
        }
    }
}

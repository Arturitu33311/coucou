/*
 * Coucou for Android — part of this SmartIsland fork (GNU GPL v3).
 */

package com.agupta07505.smartisland.coucou

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.SurfaceTexture
import android.graphics.Typeface
import android.media.MediaPlayer
import android.opengl.EGL14
import android.opengl.EGLConfig
import android.opengl.EGLContext
import android.opengl.EGLDisplay
import android.opengl.EGLSurface
import android.opengl.GLES11Ext
import android.opengl.GLES20
import android.opengl.GLUtils
import android.os.Handler
import android.os.HandlerThread
import android.service.wallpaper.WallpaperService
import android.view.Surface
import android.view.SurfaceHolder
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Locale
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Black-and-white video wallpapers, the same set as the laptop. Files live in `files/fondos/<kind>/` (kind = `lock` or `home`),
 * a loop `<id>.mp4` and a still `<id>.jpg` per wallpaper; a scene without real motion has only the `.jpg`. The saver (flat
 * battery / Android's battery saver, see [WallpaperPowerGate]) shows the still. Everything is silent and pauses off-screen.
 * The wallpaper changes each time it comes back on screen (see [rotateMs]) and the loop starts at a random point.
 * On the lock screen a clock is drawn over the picture ([ClockArt]): the video goes through OpenGL so it can be composed.
 */
abstract class VideoWallpaperBase(private val kind: String) : WallpaperService() {
    override fun onCreateEngine(): Engine = Eng()

    private val clockOn: Boolean
        get() = kind == "lock" && getSharedPreferences("coucou_phone", Context.MODE_PRIVATE).getBoolean("lock_clock", true)

    private inner class Eng : Engine() {
        private var mp: MediaPlayer? = null
        private var gl: VideoGl? = null
        private var surfaceOk = false
        private var stillFile: File? = NONE
        private var visible = false
        private var sw = 0
        private var sh = 0
        private val gate = WallpaperPowerGate.Watcher(this@VideoWallpaperBase) { if (visible) show() }
        private val ui = Handler(android.os.Looper.getMainLooper())
        private val minuteTick = object : Runnable {
            override fun run() { if (visible && gl == null && stillFile !== NONE) drawStill(stillFile); ui.postDelayed(this, 60_000L) }
        }

        /** One UI never tells the lock wallpaper it was hidden, so the screen itself decides: off = next one, on = show it. */
        private var forceNext = false
        private var pinned: String? = null   // lock: the picture chosen when the screen went off, kept until the next time it goes off
        private val screenRx = object : android.content.BroadcastReceiver() {
            override fun onReceive(c: Context, i: android.content.Intent) {
                when (i.action) {
                    android.content.Intent.ACTION_SCREEN_OFF -> {
                        // One UI keeps showing the last frame drawn while the screen was off: pick and draw the NEXT picture now
                        stopVideo(); pinned = null; forceNext = true; pinned = pick()
                        pinned?.let { if (surfaceOk) drawStill(File(filesDir, "fondos/lock/$it.jpg")) }
                    }
                    android.content.Intent.ACTION_SCREEN_ON -> if (surfaceOk && gl == null && mp == null) show()   // the event can come late: do not restart what is already on
                }
            }
        }

        override fun onCreate(surfaceHolder: SurfaceHolder) {
            super.onCreate(surfaceHolder); gate.start()
            if (kind == "lock") {
                val f = android.content.IntentFilter().apply {
                    addAction(android.content.Intent.ACTION_SCREEN_OFF); addAction(android.content.Intent.ACTION_SCREEN_ON)
                }
                androidx.core.content.ContextCompat.registerReceiver(this@VideoWallpaperBase, screenRx, f, androidx.core.content.ContextCompat.RECEIVER_NOT_EXPORTED)
            }
        }
        override fun onDestroy() {
            ui.removeCallbacks(minuteTick); gate.stop(); stopVideo()
            if (kind == "lock") runCatching { unregisterReceiver(screenRx) }
            super.onDestroy()
        }

        override fun onSurfaceCreated(holder: SurfaceHolder) { surfaceOk = true; if (visible) show() }
        override fun onSurfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
            sw = width; sh = height
            if (visible) show()
        }
        override fun onSurfaceDestroyed(holder: SurfaceHolder) { surfaceOk = false; stopVideo() }

        override fun onVisibilityChanged(v: Boolean) {
            visible = v
            ui.removeCallbacks(minuteTick)
            if (v) { show(); ui.postDelayed(minuteTick, 60_000L) } else stopVideo()
        }

        private fun stopVideo() {
            runCatching { mp?.release() }; mp = null
            gl?.release(); gl = null
            stillFile = NONE
        }

        private fun show() {
            if (!surfaceOk) return
            stopVideo()
            val id = pick()
            val dir = File(filesDir, "fondos/$kind")
            val still = File(dir, "$id.jpg")
            val video = File(dir, "$id.mp4")
            if (id == null || gate.saver || !video.exists()) { drawStill(if (still.exists()) still else null); return }
            runCatching {
                val w = if (sw > 0) sw else surfaceHolder.surfaceFrame.width()
                val h = if (sh > 0) sh else surfaceHolder.surfaceFrame.height()
                val g = VideoGl(surfaceHolder.surface, w, h, if (clockOn) ClockArt(this@VideoWallpaperBase, w, h, id) else null)
                val vs = g.start() ?: error("gl")
                gl = g
                val p = MediaPlayer()
                mp = p
                p.setDataSource(video.path)
                p.setSurface(vs)
                p.isLooping = true
                p.setVolume(0f, 0f)
                p.setOnVideoSizeChangedListener { _, vw, vh -> g.setVideoSize(vw, vh) }
                p.setOnPreparedListener { pl ->
                    // start somewhere in the loop, not always at second 0
                    val d = pl.duration
                    if (d > 2000) runCatching { pl.seekTo((Math.random() * (d - 1500)).toInt()) }
                    pl.start()
                }
                p.setOnErrorListener { _, _, _ -> stopVideo(); drawStill(if (still.exists()) still else null); true }
                p.prepareAsync()
            }.onFailure { stopVideo(); drawStill(if (still.exists()) still else null) }
        }

        private fun drawStill(f: File?) {
            stillFile = f
            val holder = surfaceHolder
            val c: Canvas = runCatching { holder.lockCanvas() }.getOrNull() ?: return
            try {
                c.drawColor(Mono.base())
                val bmp = f?.let { BitmapFactory.decodeFile(it.path) }
                if (bmp != null) {
                    val s = maxOf(c.width.toFloat() / bmp.width, c.height.toFloat() / bmp.height)
                    val m = Matrix().apply { postScale(s, s); postTranslate((c.width - bmp.width * s) / 2f, (c.height - bmp.height * s) / 2f) }
                    c.drawBitmap(bmp, m, null)
                    bmp.recycle()
                }
                if (clockOn) {
                    val art = ClockArt(this@VideoWallpaperBase, c.width, c.height, f?.nameWithoutExtension)
                    c.drawBitmap(art.bitmap(), art.x, art.y, null)
                }
            } finally { runCatching { holder.unlockCanvasAndPost(c) } }
        }

        /** The id on show: a new one each time it comes back on screen (lock) after [rotateMs], going through all of them before repeating. */
        private fun pick(): String? {
            val dir = File(filesDir, "fondos/$kind")
            val ids = dir.listFiles { f -> f.extension == "jpg" }?.map { it.nameWithoutExtension }?.sorted().orEmpty()
            if (ids.isEmpty()) return null
            if (kind == "lock" && pinned != null && pinned in ids) return pinned
            val now = System.currentTimeMillis()
            val last = lastId[kind]
            if (forceNext) forceNext = false
            else if (last != null && last in ids && now - (lastAt[kind] ?: 0L) < rotateMs) return last
            val bag = bags.getOrPut(kind) { ArrayList() }
            bag.retainAll(ids.toSet())
            if (bag.isEmpty()) { bag.addAll(ids.shuffled()); if (bag.size > 1 && bag.last() == last) bag.reverse() }
            val next = bag.removeAt(bag.size - 1)
            lastId[kind] = next; lastAt[kind] = now
            if (kind == "lock") getSharedPreferences("coucou_phone", Context.MODE_PRIVATE).edit().putString("bn_id", next).apply()   // the home screen shows the same picture
            return next
        }
    }

    /** Lock: a new wallpaper every time the screen comes on (8 s guard against flicker); home: every 10 minutes. */
    private val rotateMs: Long get() = if (kind == "lock") 8_000L else 600_000L

    private companion object {
        val NONE = File("/none")
        val lastId = HashMap<String, String>()
        val lastAt = HashMap<String, Long>()
        val bags = HashMap<String, ArrayList<String>>()
    }
}

/** Lock screen: the lively version, with a clock. */
class VideoLockWallpaperService : VideoWallpaperBase("lock")

/** Home screen: the same wallpapers a bit darker (own folder) so the icons read. */
class VideoHomeWallpaperService : VideoWallpaperBase("home")

/**
 * The lock clock: thin white time with a soft dark outline (reads on white or black art), the date under it. Top left, under the
 * island and clear of the middle of the picture and of the notifications. Rebuilt when the minute changes.
 */
internal class ClockArt(private val ctx: Context, private val sw: Int, private val sh: Int, id: String?) {
    val x = 0f
    val y = 0f
    /** One clock per picture: style, box and ink colour come from fondos/lock/clock.json (made by analysing where each picture is empty). */
    private class Cfg(val s: String, val a: String, val bx: Float, val by: Float, val bw: Float, val dark: Boolean)
    private val cfg: Cfg = runCatching {
        val o = org.json.JSONObject(File(ctx.filesDir, "fondos/lock/clock.json").readText()).getJSONObject(id ?: "")
        Cfg(o.getString("s"), o.getString("a"), o.getDouble("x").toFloat(), o.getDouble("y").toFloat(), o.getDouble("w").toFloat(), o.getString("k") == "k")
    }.getOrDefault(Cfg("fino", "l", 0.07f, 0.10f, 0.78f, false))

    private var bmp: Bitmap? = null
    private var key = -1
    private val fg = if (cfg.dark) Color.BLACK else Color.WHITE
    private val halo = if (cfg.dark) Color.argb(170, 255, 255, 255) else Color.argb(150, 0, 0, 0)
    private val tf12 = SimpleDateFormat("h:mm", Locale.US)
    private val tf24 = SimpleDateFormat("HH:mm", Locale.US)
    private val df = SimpleDateFormat("EEE d MMM", Locale("es"))

    fun minuteKey(): Int = Calendar.getInstance().let { it.get(Calendar.DAY_OF_YEAR) * 1440 + it.get(Calendar.HOUR_OF_DAY) * 60 + it.get(Calendar.MINUTE) }

    private fun paint(face: Typeface, size: Float, letter: Float = 0f, stroke: Boolean = false, color: Int = fg) = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        typeface = face; textSize = size; letterSpacing = letter; this.color = color
        if (stroke) { style = Paint.Style.STROKE; strokeWidth = size * 0.045f; strokeJoin = Paint.Join.ROUND }
        textAlign = when (cfg.a) { "r" -> Paint.Align.RIGHT; "c" -> Paint.Align.CENTER; else -> Paint.Align.LEFT }
    }
    /** Text with a soft halo under it, so it reads on both bright and dark parts of the picture. */
    private fun txt(c: Canvas, t: String, x: Float, y: Float, face: Typeface, size: Float, letter: Float = 0f) {
        c.drawText(t, x, y, paint(face, size, letter, true, halo)); c.drawText(t, x, y, paint(face, size, letter))
    }

    /** [bitmap] rebuilt only if the minute changed: the whole screen, transparent, with the clock drawn where this picture has room. */
    fun bitmap(): Bitmap {
        val k = minuteKey()
        val b = bmp ?: Bitmap.createBitmap(sw, sh, Bitmap.Config.ARGB_8888).also { bmp = it }
        if (k != key) {
            key = k
            b.eraseColor(Color.TRANSPARENT)
            val c = Canvas(b)
            val now = java.util.Date()
            val date = df.format(now).uppercase(Locale("es"))
            val w = sw.toFloat()
            val top = cfg.by * sh
            val left = cfg.bx * w
            val ax = when (cfg.a) { "r" -> left + cfg.bw * w; "c" -> left + cfg.bw * w / 2f; else -> left }
            val light = Typeface.create("sans-serif-light", Typeface.NORMAL)
            val cond = Typeface.create("sans-serif-condensed", Typeface.BOLD)
            when (cfg.s) {
                "apilado" -> {
                    val t = tf24.format(now).split(":")
                    txt(c, t[0], ax, top + w * 0.36f, cond, w * 0.42f)
                    txt(c, t[1], ax, top + w * 0.70f, cond, w * 0.42f)
                    txt(c, date, ax, top + w * 0.82f, light, w * 0.045f, 0.2f)
                }
                "contorno" -> {
                    val t = tf12.format(now)
                    c.drawText(t, ax, top + w * 0.34f, paint(Typeface.create("sans-serif", Typeface.BOLD), w * 0.34f, 0f, true))
                    txt(c, date, ax, top + w * 0.43f, light, w * 0.045f, 0.3f)
                }
                "condensado" -> {
                    txt(c, tf12.format(now), ax, top + w * 0.30f, cond, w * 0.30f)
                    txt(c, date, ax, top + w * 0.38f, Typeface.create("sans-serif-medium", Typeface.NORMAL), w * 0.044f, 0.35f)
                }
                "serif" -> {
                    txt(c, tf12.format(now), ax, top + w * 0.22f, Typeface.create(Typeface.SERIF, Typeface.ITALIC), w * 0.22f)
                    val p = paint(light, 1f); p.strokeWidth = w * 0.004f; p.color = fg; p.alpha = 190
                    c.drawLine(w * 0.35f, top + w * 0.27f, w * 0.65f, top + w * 0.27f, p)
                    txt(c, date, ax, top + w * 0.35f, Typeface.create(Typeface.SERIF, Typeface.NORMAL), w * 0.04f, 0.2f)
                }
                "mono" -> {
                    txt(c, tf24.format(now), ax, top + w * 0.17f, Typeface.create(Typeface.MONOSPACE, Typeface.BOLD), w * 0.17f)
                    txt(c, "> $date", ax, top + w * 0.25f, Typeface.MONOSPACE, w * 0.035f)
                }
                "vertical" -> {
                    c.save(); c.translate(left, top + cfg.bw * 0 + w * 0.72f); c.rotate(-90f)
                    val t = tf24.format(now)
                    val p1 = paint(light, w * 0.17f); p1.textAlign = Paint.Align.LEFT
                    val p1o = paint(light, w * 0.17f, 0f, true, halo); p1o.textAlign = Paint.Align.LEFT
                    c.drawText(t, 0f, w * 0.16f, p1o); c.drawText(t, 0f, w * 0.16f, p1)
                    val p2 = paint(light, w * 0.04f, 0.3f); p2.textAlign = Paint.Align.LEFT
                    val p2o = paint(light, w * 0.04f, 0.3f, true, halo); p2o.textAlign = Paint.Align.LEFT
                    c.drawText(date, 0f, w * 0.23f, p2o); c.drawText(date, 0f, w * 0.23f, p2)
                    c.restore()
                }
                "barra" -> {
                    txt(c, tf12.format(now), ax, top + w * 0.17f, light, w * 0.17f)
                    val cal = Calendar.getInstance(); val frac = (cal.get(Calendar.HOUR_OF_DAY) * 60 + cal.get(Calendar.MINUTE)) / 1440f
                    val bp = Paint(Paint.ANTI_ALIAS_FLAG)
                    val bx0 = left; val bw = cfg.bw * w; val by = top + w * 0.215f
                    bp.color = halo; c.drawRoundRect(bx0 - 1f, by - 1f, bx0 + bw + 1f, by + w * 0.01f + 1f, 9f, 9f, bp)
                    bp.color = fg; bp.alpha = 90; c.drawRoundRect(bx0, by, bx0 + bw, by + w * 0.008f, 9f, 9f, bp)
                    bp.alpha = 255; c.drawRoundRect(bx0, by, bx0 + bw * frac, by + w * 0.008f, 9f, 9f, bp)
                    txt(c, "$date · ${(frac * 100).toInt()}% DEL DÍA", ax, top + w * 0.28f, light, w * 0.034f, 0.14f)
                }
                else -> {   // fino
                    txt(c, tf12.format(now), ax, top + w * 0.20f, light, w * 0.22f)
                    txt(c, date, ax + (if (cfg.a == "l") w * 0.01f else 0f), top + w * 0.275f, light, w * 0.042f, 0.14f)
                }
            }
        }
        return b
    }
}

/** Video (MediaPlayer → SurfaceTexture) drawn with OpenGL on the wallpaper surface, "cover" scaled, with the [clock] on top. */
internal class VideoGl(private val target: Surface, private val w: Int, private val h: Int, private val clock: ClockArt?) {
    private val thread = HandlerThread("coucou-videogl").apply { start() }
    private val handler = Handler(thread.looper)
    private var dpy: EGLDisplay = EGL14.EGL_NO_DISPLAY
    private var ctx: EGLContext = EGL14.EGL_NO_CONTEXT
    private var surf: EGLSurface = EGL14.EGL_NO_SURFACE
    private var st: SurfaceTexture? = null
    private var vSurface: Surface? = null
    private var progVideo = 0
    private var progClock = 0
    private var texVideo = 0
    private var texClock = 0
    private var clockKey = -1
    @Volatile private var vw = 0
    @Volatile private var vh = 0
    @Volatile private var dead = false
    private val stm = FloatArray(16)
    private val quad = ByteBuffer.allocateDirect(8 * 4).order(ByteOrder.nativeOrder()).asFloatBuffer()
    private val uv = ByteBuffer.allocateDirect(8 * 4).order(ByteOrder.nativeOrder()).asFloatBuffer()

    /** Starts the GL thread; returns the Surface the player must write to, or null if GL could not start. */
    fun start(): Surface? {
        val latch = CountDownLatch(1)
        var ok = false
        handler.post {
            ok = runCatching { init() }.isSuccess
            latch.countDown()
        }
        if (!latch.await(3, TimeUnit.SECONDS) || !ok) { release(); return null }
        return vSurface
    }

    fun setVideoSize(width: Int, height: Int) { vw = width; vh = height; handler.post { if (!dead) draw() } }

    fun release() {
        dead = true
        handler.post {
            runCatching { st?.setOnFrameAvailableListener(null); st?.release(); vSurface?.release() }
            runCatching {
                if (dpy != EGL14.EGL_NO_DISPLAY) {
                    EGL14.eglMakeCurrent(dpy, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_CONTEXT)
                    if (surf != EGL14.EGL_NO_SURFACE) EGL14.eglDestroySurface(dpy, surf)
                    if (ctx != EGL14.EGL_NO_CONTEXT) EGL14.eglDestroyContext(dpy, ctx)
                    EGL14.eglTerminate(dpy)
                }
            }
            thread.quitSafely()
        }
    }

    private fun init() {
        dpy = EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY)
        val v = IntArray(2); EGL14.eglInitialize(dpy, v, 0, v, 1)
        val cfgAttr = intArrayOf(EGL14.EGL_RED_SIZE, 8, EGL14.EGL_GREEN_SIZE, 8, EGL14.EGL_BLUE_SIZE, 8, EGL14.EGL_ALPHA_SIZE, 8,
            EGL14.EGL_RENDERABLE_TYPE, EGL14.EGL_OPENGL_ES2_BIT, EGL14.EGL_NONE)
        val cfgs = arrayOfNulls<EGLConfig>(1); val n = IntArray(1)
        EGL14.eglChooseConfig(dpy, cfgAttr, 0, cfgs, 0, 1, n, 0)
        ctx = EGL14.eglCreateContext(dpy, cfgs[0], EGL14.EGL_NO_CONTEXT, intArrayOf(EGL14.EGL_CONTEXT_CLIENT_VERSION, 2, EGL14.EGL_NONE), 0)
        surf = EGL14.eglCreateWindowSurface(dpy, cfgs[0], target, intArrayOf(EGL14.EGL_NONE), 0)
        check(EGL14.eglMakeCurrent(dpy, surf, surf, ctx))
        progVideo = program(VS, FS_OES)
        progClock = program(VS, FS_2D)
        val t = IntArray(2); GLES20.glGenTextures(2, t, 0); texVideo = t[0]; texClock = t[1]
        GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, texVideo)
        for (p in intArrayOf(GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_TEXTURE_MAG_FILTER)) GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, p, GLES20.GL_LINEAR)
        GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_CLAMP_TO_EDGE)
        GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_WRAP_T, GLES20.GL_CLAMP_TO_EDGE)
        GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, texClock)
        for (p in intArrayOf(GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_TEXTURE_MAG_FILTER)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, p, GLES20.GL_LINEAR)
        GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_CLAMP_TO_EDGE)
        GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, GLES20.GL_TEXTURE_WRAP_T, GLES20.GL_CLAMP_TO_EDGE)
        val s = SurfaceTexture(texVideo)
        s.setOnFrameAvailableListener({ if (!dead) draw() }, handler)
        st = s
        vSurface = Surface(s)
    }

    private fun draw() {
        val s = st ?: return
        runCatching {
            if (!EGL14.eglMakeCurrent(dpy, surf, surf, ctx)) return
            s.updateTexImage(); s.getTransformMatrix(stm)
            GLES20.glViewport(0, 0, w, h)
            GLES20.glClearColor(0f, 0f, 0f, 1f); GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT)
            // cover: show the middle part of the video that fills the screen
            var sx = 1f; var sy = 1f
            if (vw > 0 && vh > 0) {
                val sa = w.toFloat() / h; val va = vw.toFloat() / vh
                if (va > sa) sx = sa / va else sy = va / sa
            }
            quad.clear(); quad.put(floatArrayOf(-1f, -1f, 1f, -1f, -1f, 1f, 1f, 1f)).position(0)
            uv.clear(); uv.put(floatArrayOf(0.5f - sx / 2, 0.5f - sy / 2, 0.5f + sx / 2, 0.5f - sy / 2, 0.5f - sx / 2, 0.5f + sy / 2, 0.5f + sx / 2, 0.5f + sy / 2)).position(0)
            GLES20.glDisable(GLES20.GL_BLEND)
            GLES20.glUseProgram(progVideo)
            GLES20.glActiveTexture(GLES20.GL_TEXTURE0)
            GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, texVideo)
            GLES20.glUniform1i(GLES20.glGetUniformLocation(progVideo, "tex"), 0)
            GLES20.glUniformMatrix4fv(GLES20.glGetUniformLocation(progVideo, "st"), 1, false, stm, 0)
            attribs(progVideo)
            GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4)

            clock?.let { c ->
                val k = c.minuteKey()
                val b = c.bitmap()
                GLES20.glActiveTexture(GLES20.GL_TEXTURE0)
                GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, texClock)
                if (k != clockKey) { clockKey = k; GLUtils.texImage2D(GLES20.GL_TEXTURE_2D, 0, b, 0) }
                val x0 = -1f; val x1 = x0 + 2f * b.width / w
                val y1 = 1f - 2f * c.y / h; val y0 = y1 - 2f * b.height / h
                quad.clear(); quad.put(floatArrayOf(x0, y0, x1, y0, x0, y1, x1, y1)).position(0)
                uv.clear(); uv.put(floatArrayOf(0f, 1f, 1f, 1f, 0f, 0f, 1f, 0f)).position(0)
                GLES20.glEnable(GLES20.GL_BLEND); GLES20.glBlendFunc(GLES20.GL_ONE, GLES20.GL_ONE_MINUS_SRC_ALPHA)
                GLES20.glUseProgram(progClock)
                GLES20.glUniform1i(GLES20.glGetUniformLocation(progClock, "tex"), 0)
                GLES20.glUniformMatrix4fv(GLES20.glGetUniformLocation(progClock, "st"), 1, false, IDENT, 0)
                attribs(progClock)
                GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4)
            }
            EGL14.eglSwapBuffers(dpy, surf)
        }
    }

    private fun attribs(p: Int) {
        val a = GLES20.glGetAttribLocation(p, "pos"); val t = GLES20.glGetAttribLocation(p, "uvIn")
        GLES20.glEnableVertexAttribArray(a); GLES20.glVertexAttribPointer(a, 2, GLES20.GL_FLOAT, false, 0, quad)
        GLES20.glEnableVertexAttribArray(t); GLES20.glVertexAttribPointer(t, 2, GLES20.GL_FLOAT, false, 0, uv)
    }

    private fun program(vs: String, fs: String): Int {
        fun sh(type: Int, src: String) = GLES20.glCreateShader(type).also { GLES20.glShaderSource(it, src); GLES20.glCompileShader(it) }
        val p = GLES20.glCreateProgram()
        GLES20.glAttachShader(p, sh(GLES20.GL_VERTEX_SHADER, vs)); GLES20.glAttachShader(p, sh(GLES20.GL_FRAGMENT_SHADER, fs))
        GLES20.glLinkProgram(p)
        return p
    }

    private companion object {
        val IDENT = floatArrayOf(1f, 0f, 0f, 0f, 0f, 1f, 0f, 0f, 0f, 0f, 1f, 0f, 0f, 0f, 0f, 1f)
        const val VS = "attribute vec2 pos; attribute vec2 uvIn; uniform mat4 st; varying vec2 uv;\n" +
            "void main(){ gl_Position = vec4(pos,0.0,1.0); uv = (st * vec4(uvIn,0.0,1.0)).xy; }"
        const val FS_OES = "#extension GL_OES_EGL_image_external : require\nprecision mediump float;\n" +
            "varying vec2 uv; uniform samplerExternalOES tex; void main(){ gl_FragColor = texture2D(tex, uv); }"
        const val FS_2D = "precision mediump float;\nvarying vec2 uv; uniform sampler2D tex; void main(){ gl_FragColor = texture2D(tex, uv); }"
    }
}

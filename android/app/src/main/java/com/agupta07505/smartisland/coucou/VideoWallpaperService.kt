/*
 * Coucou for Android — part of this SmartIsland fork (GNU GPL v3).
 */

package com.agupta07505.smartisland.coucou

import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.media.MediaPlayer
import android.service.wallpaper.WallpaperService
import android.view.SurfaceHolder
import java.io.File

/**
 * Black-and-white video wallpapers, the same set as the laptop. Files live in `files/fondos/<kind>/` (kind = `lock` or `home`),
 * a loop `<id>.mp4` and a still `<id>.jpg` per wallpaper; a scene without real motion has only the `.jpg`. The saver (flat
 * battery / Android's battery saver, see [WallpaperPowerGate]) shows the still. Everything is silent and pauses off-screen.
 * The wallpaper changes each time it comes back on screen (see [rotateMs]) and the loop starts at a random point.
 */
abstract class VideoWallpaperBase(private val kind: String) : WallpaperService() {
    override fun onCreateEngine(): Engine = Eng()

    private inner class Eng : Engine() {
        private var mp: MediaPlayer? = null
        private var surfaceOk = false
        private var visible = false
        private val gate = WallpaperPowerGate.Watcher(this@VideoWallpaperBase) { if (visible) show() }

        override fun onCreate(surfaceHolder: SurfaceHolder) { super.onCreate(surfaceHolder); gate.start() }
        override fun onDestroy() { gate.stop(); stopVideo(); super.onDestroy() }

        override fun onSurfaceCreated(holder: SurfaceHolder) { surfaceOk = true; if (visible) show() }
        override fun onSurfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) { if (visible) show() }
        override fun onSurfaceDestroyed(holder: SurfaceHolder) { surfaceOk = false; stopVideo() }

        override fun onVisibilityChanged(v: Boolean) {
            visible = v
            if (v) show() else stopVideo()
        }

        private fun stopVideo() { runCatching { mp?.release() }; mp = null }

        private fun show() {
            if (!surfaceOk) return
            stopVideo()
            val id = pick()
            val dir = File(filesDir, "fondos/$kind")
            val still = File(dir, "$id.jpg")
            val video = File(dir, "$id.mp4")
            if (id == null || gate.saver || !video.exists()) { drawStill(if (still.exists()) still else null); return }
            runCatching {
                val p = MediaPlayer()
                mp = p
                p.setDataSource(video.path)
                p.setSurface(surfaceHolder.surface)
                p.isLooping = true
                p.setVolume(0f, 0f)
                p.setVideoScalingMode(MediaPlayer.VIDEO_SCALING_MODE_SCALE_TO_FIT_WITH_CROPPING)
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
                } else c.drawColor(Color.rgb(9, 9, 9))
            } finally { runCatching { holder.unlockCanvasAndPost(c) } }
        }

        /** The id on show: a new one each time it comes back on screen (lock) after [rotateMs], going through all of them before repeating. */
        private fun pick(): String? {
            val dir = File(filesDir, "fondos/$kind")
            val ids = dir.listFiles { f -> f.extension == "jpg" }?.map { it.nameWithoutExtension }?.sorted().orEmpty()
            if (ids.isEmpty()) return null
            val now = System.currentTimeMillis()
            val last = lastId[kind]
            if (last != null && last in ids && now - (lastAt[kind] ?: 0L) < rotateMs) return last
            val bag = bags.getOrPut(kind) { ArrayList() }
            bag.retainAll(ids.toSet())
            if (bag.isEmpty()) { bag.addAll(ids.shuffled()); if (bag.size > 1 && bag.last() == last) bag.reverse() }
            val next = bag.removeAt(bag.size - 1)
            lastId[kind] = next; lastAt[kind] = now
            return next
        }
    }

    /** Lock: a new wallpaper every time the screen comes on (8 s guard against flicker); home: every 10 minutes. */
    private val rotateMs: Long get() = if (kind == "lock") 8_000L else 600_000L

    private companion object {
        val lastId = HashMap<String, String>()
        val lastAt = HashMap<String, Long>()
        val bags = HashMap<String, ArrayList<String>>()
    }
}

/** Lock screen: the lively version. */
class VideoLockWallpaperService : VideoWallpaperBase("lock")

/** Home screen: the same wallpapers a bit darker (own folder) so the icons read. */
class VideoHomeWallpaperService : VideoWallpaperBase("home")

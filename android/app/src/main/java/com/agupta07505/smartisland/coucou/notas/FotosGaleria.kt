package com.agupta07505.smartisland.coucou.notas

import android.Manifest
import android.content.ContentUris
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Build
import android.provider.MediaStore
import androidx.core.content.ContextCompat
import java.io.File

/**
 * The phone's gallery, as little of it as possible: only photos in the camera folder (no screenshots, chats or downloads),
 * and only within the minutes of a class. Photos leave the phone reduced to [LADO_MAX] px.
 */
class FotosGaleria(private val context: Context) : LectorGaleria {

    override fun candidatas(desdeMs: Long, hastaMs: Long): List<FotoToma> {
        if (!permitido(context)) return emptyList()
        val out = mutableListOf<FotoToma>()
        val cols = arrayOf(MediaStore.Images.Media._ID, MediaStore.Images.Media.DATE_TAKEN, MediaStore.Images.Media.DATE_ADDED)
        // DATE_ADDED is in seconds; DATE_TAKEN (ms) may be missing, so the query filters on the one that always exists.
        val sel = "${MediaStore.Images.Media.DATE_ADDED} BETWEEN ? AND ?" + camara()
        val args = arrayOf((desdeMs / 1000).toString(), (hastaMs / 1000).toString())
        runCatching {
            context.contentResolver.query(
                MediaStore.Images.Media.EXTERNAL_CONTENT_URI, cols, sel, args, "${MediaStore.Images.Media.DATE_ADDED} ASC",
            )?.use { c ->
                while (c.moveToNext()) {
                    out += FotoToma(c.getLong(0).toString(), c.getLong(1).takeIf { it > 0 }, c.getLong(2))
                }
            }
        }
        return out
    }

    override fun copiar(id: String, out: File): Boolean = runCatching {
        val uri = ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id.toLong())
        val cr = context.contentResolver
        val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        cr.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, opts) }
        if (opts.outWidth <= 0) return false
        var paso = 1
        while (maxOf(opts.outWidth, opts.outHeight) / (paso * 2) >= LADO_MAX) paso *= 2
        val bmp = cr.openInputStream(uri)?.use {
            BitmapFactory.decodeStream(it, null, BitmapFactory.Options().apply { inSampleSize = paso })
        } ?: return false
        val lado = maxOf(bmp.width, bmp.height)
        val final = if (lado > LADO_MAX) {
            val k = LADO_MAX.toFloat() / lado
            Bitmap.createScaledBitmap(bmp, (bmp.width * k).toInt().coerceAtLeast(1), (bmp.height * k).toInt().coerceAtLeast(1), true)
        } else bmp
        out.outputStream().use { final.compress(Bitmap.CompressFormat.JPEG, 82, it) }
        true
    }.getOrDefault(false)

    private fun camara(): String =
        if (Build.VERSION.SDK_INT >= 29) " AND ${MediaStore.Images.Media.RELATIVE_PATH} LIKE 'DCIM/Camera%'"
        else " AND ${MediaStore.Images.Media.DATA} LIKE '%/DCIM/Camera/%'"

    companion object {
        const val LADO_MAX = 1600

        fun permiso(): String =
            if (Build.VERSION.SDK_INT >= 33) Manifest.permission.READ_MEDIA_IMAGES else Manifest.permission.READ_EXTERNAL_STORAGE

        fun permitido(context: Context) =
            ContextCompat.checkSelfPermission(context, permiso()) == PackageManager.PERMISSION_GRANTED

        private const val PREFS = "notas"
        private const val CLAVE = "fotos_automaticas"

        /** Off until Alan turns it on: reading the gallery is the one thing Notas does that is not the microphone. */
        fun activadas(context: Context) =
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(CLAVE, false)

        fun activar(context: Context, on: Boolean) =
            context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean(CLAVE, on).apply()
    }
}

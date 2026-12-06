package com.agupta07505.smartisland.coucou.notas

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import androidx.core.content.ContextCompat

/**
 * The single way to start a class recording: the Notas screen, the button on its card and the
 * quick-settings tile all come through here, so they cannot drift apart.
 */
object NotasArranque {
    private const val PREFS = "notas"
    private const val ULTIMA = "ultima_materia"

    /** The subject to record: the class on now, or the last one used. */
    fun materiaPara(clase: ClaseAhora?, ultima: String?): String? =
        clase?.materia?.takeIf { it.isNotBlank() } ?: ultima?.takeIf { it.isNotBlank() }

    const val SIN_MATERIA = "SIN MATERIA"
    private const val MATERIAS = "materias"

    /** What the screen preselects, so it can always record, with or without network. */
    fun materiaInicial(clase: ClaseAhora?, ultima: String?, materias: List<String>): String =
        materiaPara(clase, ultima) ?: materias.firstOrNull() ?: SIN_MATERIA

    fun guardarMaterias(context: Context, materias: List<String>) {
        if (materias.isEmpty()) return
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(MATERIAS, materias.joinToString("\n")).apply()
    }

    /** The subject list from the last time the server answered. */
    fun materiasGuardadas(context: Context): List<String> =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(MATERIAS, null)
            ?.split("\n")?.filter { it.isNotBlank() }.orEmpty()

    fun recordar(context: Context, materia: String) {
        if (materia.isBlank()) return
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(ULTIMA, materia).apply()
    }

    fun ultima(context: Context): String? =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(ULTIMA, null)

    fun tieneMicrofono(context: Context): Boolean =
        ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    /**
     * Starts with the class on now (or the last subject). Blocking: call it from a background thread.
     * Returns false when there is no subject at all, so the caller can send the user to the screen.
     */
    fun iniciarConDeteccion(context: Context, segundoMic: Boolean = false): Boolean {
        // short wait: with the VPN down the recording must still start at once
        val clase = runCatching { NotasApi(esperaMs = 2500).claseAhora() }.getOrNull()
        val materia = materiaPara(clase, ultima(context)) ?: return false
        // Android can refuse a microphone service started from the background: report it instead of crashing
        return runCatching { NotasService.start(context, materia, materia, segundoMic) }.isSuccess
    }
}

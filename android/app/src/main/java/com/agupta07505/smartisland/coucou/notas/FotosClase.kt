package com.agupta07505.smartisland.coucou.notas

import kotlin.math.max
import kotlin.math.min

data class FotoToma(val id: String, val tomadaMs: Long?, val agregadaS: Long)

data class FotoEnClase(val id: String, val offsetS: Int, val tomadaMs: Long)

object FotosClase {
    const val MARGEN_S = 120

    fun ubicar(inicioMs: Long, finMs: Long, fotos: List<FotoToma>, margenS: Int = MARGEN_S): List<FotoEnClase> {
        if (finMs < inicioMs) return emptyList()

        return fotos
            .distinctBy { it.id }
            .map { f ->
                val t = if ((f.tomadaMs ?: 0L) > 0) f.tomadaMs!! else f.agregadaS * 1000
                t to f
            }
            .filter { (t, _) ->
                t >= inicioMs - margenS * 1000L && t <= finMs + margenS * 1000L
            }
            .map { (t, f) ->
                val offsetS = ((t.coerceIn(inicioMs, finMs) - inicioMs) / 1000).toInt()
                FotoEnClase(f.id, offsetS, t)
            }
            .sortedWith(compareBy({ it.tomadaMs }, { it.id }))
    }
}

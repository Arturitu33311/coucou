package com.agupta07505.smartisland.coucou.notas

import java.io.File

/**
 * Photos of classes that already ended, taken while Notas was not looking (the switch was off, the APK was older, the phone
 * was off during the class). The server says when each class started and ended and which photos it already has; what is left
 * goes to the upload queue under that class. The server accepts photos for a closed class and redoes its note.
 */
object FotosPasadas {
    const val DIAS = 7

    /** How many photos were queued. */
    fun buscar(
        sesiones: List<SesionInfo>,
        galeria: LectorGaleria,
        cola: UploadQueue,
        ahoraMs: Long,
        dias: Int = DIAS,
    ): Int {
        var total = 0
        for (s in sesiones) {
            val ini = s.inicioMs ?: continue
            val fin = s.finMs ?: continue
            if (s.estado == "grabando" || ahoraMs - fin > dias * 86_400_000L) continue
            val dir = cola.sessionDir(s.id)
            val n = FotosSesion.preparar(dir, ini, fin, galeria, omitir = s.fotos)
            if (n > 0) {
                // already closed on the server: the queue only has to send the photos and then forget the folder
                File(dir, UploadQueue.TERMINADO).writeText("1")
                total += n
            } else if (dir.list().isNullOrEmpty()) dir.delete()
        }
        return total
    }
}

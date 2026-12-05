package com.agupta07505.smartisland.coucou.notas

/** One sample per second of the recorder's loudest amplitude (0..32767). */
class DetectorSilencio(private val umbral: Int = 300, private val segundos: Int = 60) {
    private var seguidos = 0
    var mudo = false
        private set

    /** True exactly once each time the silence reaches `segundos`. */
    fun muestra(amplitud: Int): Boolean {
        if (amplitud >= umbral) {
            reiniciar()
            return false
        }
        seguidos++
        if (mudo || seguidos < segundos) return false
        mudo = true
        return true
    }

    fun reiniciar() {
        seguidos = 0
        mudo = false
    }
}

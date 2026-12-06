/*
 * Coucou for Android — part of this SmartIsland fork (GNU GPL v3).
 */

package com.agupta07505.smartisland.coucou.assist.wake

import android.content.Context
import com.k2fsa.sherpa.onnx.FeatureConfig
import com.k2fsa.sherpa.onnx.KeywordSpotter
import com.k2fsa.sherpa.onnx.KeywordSpotterConfig
import com.k2fsa.sherpa.onnx.OnlineModelConfig
import com.k2fsa.sherpa.onnx.OnlineStream
import com.k2fsa.sherpa.onnx.OnlineTransducerModelConfig

/**
 * The keyword spotter ("hey Jinx"), all on the phone: a 3 M-parameter model listens to 16 kHz sound and says only
 * whether the phrase was spoken. No sound leaves the phone and none is kept. The phrase, its boost and threshold
 * are in `assets/wake/keywords.txt` (tuned on synthetic voices: see android/docs/HEY-JINX.md).
 */
class WakeEngine(context: Context) : AutoCloseable {
    private val spotter: KeywordSpotter
    private var stream: OnlineStream

    init {
        val dir = "wake"
        val model = OnlineModelConfig(
            transducer = OnlineTransducerModelConfig(
                encoder = "$dir/encoder.onnx",
                decoder = "$dir/decoder.onnx",
                joiner = "$dir/joiner.onnx",
            ),
            tokens = "$dir/tokens.txt",
            numThreads = 1,
            provider = "cpu",
        )
        spotter = KeywordSpotter(
            context.assets,
            KeywordSpotterConfig(
                featConfig = FeatureConfig(sampleRate = SAMPLE_RATE, featureDim = 80),
                modelConfig = model,
                keywordsFile = "$dir/keywords.txt",
            ),
        )
        stream = spotter.createStream("")
    }

    /** Feeds [count] samples; true when the phrase was just heard (the stream is then reset for the next one). */
    fun feed(samples: ShortArray, count: Int): Boolean {
        val f = FloatArray(count) { samples[it] / 32768f }
        stream.acceptWaveform(f, SAMPLE_RATE)
        var heard = false
        while (spotter.isReady(stream)) {
            spotter.decode(stream)
            if (spotter.getResult(stream).keyword.isNotEmpty()) {
                heard = true
                spotter.reset(stream)
            }
        }
        return heard
    }

    /** Forgets what was heard (after a pause in listening, so an old half-phrase cannot join a new one). */
    fun clear() {
        stream.release()
        stream = spotter.createStream("")
    }

    override fun close() {
        stream.release()
        spotter.release()
    }

    companion object {
        const val SAMPLE_RATE = 16_000
    }
}

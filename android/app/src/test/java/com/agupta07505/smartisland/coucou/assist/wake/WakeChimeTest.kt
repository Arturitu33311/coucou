package com.agupta07505.smartisland.coucou.assist.wake

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class WakeChimeTest {
    @Test fun lastsAboutAFifthOfASecondAndIsSoft() {
        val s = WakeChime.samples()
        assertEquals(44_100 * 210 / 1000, s.size)
        val peak = s.maxOf { kotlin.math.abs(it.toInt()) }
        assertTrue("soft: $peak", peak < 0.4 * Short.MAX_VALUE)
        assertTrue("audible: $peak", peak > 0.2 * Short.MAX_VALUE)
    }

    @Test fun startsAndEndsAtSilenceSoItDoesNotClick() {
        val s = WakeChime.samples()
        assertEquals(0, s.first().toInt())
        assertTrue(kotlin.math.abs(s.last().toInt()) < 400)
    }
}

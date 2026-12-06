package com.agupta07505.smartisland.coucou.assist.wake

import org.junit.Assert.assertEquals
import org.junit.Test

class WakeGateTest {
    private val idle = WakeGate.State(enabled = true, pcHasPresence = false, inCall = false, micTaken = false, sheetOpen = false)

    @Test fun listensWhenOnAndNobodyElseAnswers() = assertEquals(true, WakeGate.shouldListen(idle))

    @Test fun restsWhenTheLaptopHasThePresence() = assertEquals(false, WakeGate.shouldListen(idle.copy(pcHasPresence = true)))

    @Test fun restsInACallOrWhenAnotherAppRecordsOrJinxIsOpen() {
        assertEquals(false, WakeGate.shouldListen(idle.copy(inCall = true)))
        assertEquals(false, WakeGate.shouldListen(idle.copy(micTaken = true)))
        assertEquals(false, WakeGate.shouldListen(idle.copy(sheetOpen = true)))
    }

    @Test fun neverListensWhenOff() = assertEquals(false, WakeGate.shouldListen(idle.copy(enabled = false)))
}

package com.agupta07505.smartisland.coucou.phone

import com.agupta07505.smartisland.coucou.assist.SecretNames
import com.agupta07505.smartisland.coucou.assist.Secrets
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MochiKeyMigrationTest {
    private class Fake(val broken: Boolean = false) : Secrets {
        val map = mutableMapOf<String, String>()
        override fun get(name: String) = map[name]
        override fun put(name: String, value: String) { check(!broken); map[name] = value }
    }

    @Test
    fun a_plain_key_moves_to_the_keystore_once() {
        val s = Fake(); var dropped = false
        assertEquals("k", migratedKey("k", s) { dropped = true })
        assertTrue(dropped)
        assertEquals("k", s.map[SecretNames.MOCHI_KEY])
        assertEquals("k", migratedKey(null, s) { error("nothing left to drop") })
    }

    @Test
    fun a_failing_keystore_never_loses_the_plain_key() {
        var dropped = false
        assertEquals("k", migratedKey("k", Fake(broken = true)) { dropped = true })
        assertFalse(dropped)
    }

    @Test
    fun no_key_is_empty() = assertEquals("", migratedKey(null, Fake()) {})
}

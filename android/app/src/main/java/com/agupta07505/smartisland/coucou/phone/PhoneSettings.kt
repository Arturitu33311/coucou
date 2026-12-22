/*
 * Coucou for Android — part of this SmartIsland fork (GNU GPL v3).
 */

package com.agupta07505.smartisland.coucou.phone

import android.content.Context
import com.agupta07505.smartisland.coucou.assist.KeystoreSecrets
import com.agupta07505.smartisland.coucou.assist.SecretNames
import com.agupta07505.smartisland.coucou.assist.Secrets

/** The two hosts the phone talks to, and the two switches. Plain preferences: secrets go to [KeystoreSecrets]. */
object PhoneSettings {
    const val SERVER = "server"
    const val LAPTOP = "laptop"

    private fun prefs(c: Context) = c.applicationContext.getSharedPreferences("coucou_phone", Context.MODE_PRIVATE)

    fun profile(c: Context, name: String) = SshProfile(
        host = prefs(c).getString("$name.host", "") ?: "",
        port = prefs(c).getInt("$name.port", 22),
        user = prefs(c).getString("$name.user", "") ?: "",
        hostKey = prefs(c).getString("$name.hostKey", "") ?: "",
    )

    fun save(c: Context, name: String, p: SshProfile) {
        prefs(c).edit()
            .putString("$name.host", p.host.trim())
            .putInt("$name.port", p.port)
            .putString("$name.user", p.user.trim())
            .putString("$name.hostKey", p.hostKey)
            .apply()
    }

    /** Anything about the host changed: what was trusted is no longer known to be this host. */
    fun changedHost(old: SshProfile, new: SshProfile) = old.host != new.host.trim() || old.port != new.port

    /** Share the tasks with Jinx's pendientes (over the server profile). */
    var Context.jinxSync: Boolean
        get() = prefs(this).getBoolean("jinxSync", false)
        set(v) = prefs(this).edit().putBoolean("jinxSync", v).apply()

    /**
     * Which phone this is (s21, s22…): what it calls itself in the beats the laptop relays and in the
     * presence server's heartbeat. By default it comes from the model, so each phone is right without
     * being told; Settings can fix it.
     */
    fun deviceId(c: Context): String {
        val saved = prefs(c).getString("deviceId", null)
        return saved?.takeIf { it in com.agupta07505.smartisland.coucou.presence.Arbiter.PHONES }
            ?: com.agupta07505.smartisland.coucou.presence.Arbiter.idForModel(android.os.Build.MODEL)
    }

    fun saveDeviceId(c: Context, id: String) {
        prefs(c).edit().putString("deviceId", id).apply()
    }

    /** Put the cover of what is playing on the lock screen (off by default: it replaces the lock wallpaper while music plays). */
    var Context.lockCover: Boolean
        get() = prefs(this).getBoolean("lockCover", false)
        set(v) = prefs(this).edit().putBoolean("lockCover", v).apply()

    /** Show synced lyrics beside the record in the car wallpaper (off by default: it asks lrclib.net for them). */
    var Context.lyricsOn: Boolean
        get() = prefs(this).getBoolean("lyricsOn", false)
        set(v) = prefs(this).edit().putBoolean("lyricsOn", v).apply()

    /**
     * Send what is copied on this phone to the laptop, without pressing anything (off by default, experimental): it reads
     * the system log for the clipboard's refusals, which needs READ_LOGS granted once over adb (see ClipWatcher).
     */
    var Context.clipToPc: Boolean
        get() = prefs(this).getBoolean("clipToPc", false)
        set(v) = prefs(this).edit().putBoolean("clipToPc", v).apply()

    /** What Mochi wears here: "auto" (the seasons, then what he is doing), "none" or an outfit id. */
    var Context.mochiOutfit: String
        get() = prefs(this).getString("mochiOutfit", "auto") ?: "auto"
        set(v) = prefs(this).edit().putString("mochiOutfit", v).apply()

    /** Animated wallpapers in battery-saver: "auto" (Android's saver or a nearly flat battery), "always" or "never". See WallpaperPowerGate. */
    var Context.wallpaperSaver: String
        get() = prefs(this).getString("wallpaperSaver", "auto") ?: "auto"
        set(v) = prefs(this).edit().putString("wallpaperSaver", v).apply()

    /** Keep Mochi in the island, with the tasks (on by default). */
    var Context.showDesk: Boolean
        get() = prefs(this).getBoolean("showDesk", true)
        set(v) = prefs(this).edit().putBoolean("showDesk", v).apply()

    /** Follow Claude Code on the laptop and answer its requests (over the laptop profile). */
    var Context.followClaude: Boolean
        get() = prefs(this).getBoolean("followClaude", false)
        set(v) = prefs(this).edit().putBoolean("followClaude", v).apply()

    /** Play the laptop's sound through the headphones kept on this phone (over the laptop profile, audio-only key). */
    var Context.audioLink: Boolean
        get() = prefs(this).getBoolean("audioLink", false)
        set(v) = prefs(this).edit().putBoolean("audioLink", v).apply()

    /** Hear Jinx's texts on this phone through presence (text only, no voice). */
    var Context.followJinx: Boolean
        get() = prefs(this).getBoolean("followJinx", false)
        set(v) = prefs(this).edit().putBoolean("followJinx", v).apply()

    /** Where presence lives (Tailscale base URL, no trailing slash). */
    fun presenceUrl(c: Context): String =
        prefs(c).getString("presenceUrl", "http://100.92.254.125:8897")
            ?: "http://100.92.254.125:8897"

    fun savePresenceUrl(c: Context, v: String) {
        prefs(c).edit().putString("presenceUrl", v.trim().trimEnd('/')).apply()
    }

    /** Where the quick Jinx's bridge lives (https through Tailscale Serve, port 8898; no trailing slash). */
    const val G2_URL_DEFAULT = "https://server.tail3dac6b.ts.net:8898"

    /** Read Jinx's notices aloud, with her voice (off until Alan turns it on). */
    fun readAloud(c: Context): Boolean = prefs(c).getBoolean("readAloud", false)

    fun setReadAloud(c: Context, on: Boolean) { prefs(c).edit().putBoolean("readAloud", on).apply() }

    fun g2Url(c: Context): String = prefs(c).getString("g2Url", G2_URL_DEFAULT) ?: G2_URL_DEFAULT

    fun saveG2Url(c: Context, v: String) {
        prefs(c).edit().putString("g2Url", v.trim().trimEnd('/')).apply()
    }

    /** Key for the presence inbox (same as ~/.config/mochi-presence/key on the server). */
    @Synchronized
    fun mochiKey(c: Context): String {
        mochiKeyCache?.let { return it }
        val secrets = KeystoreSecrets(c)
        val plain = prefs(c).getString(PLAIN_MOCHI_KEY, null)
        val key = migratedKey(plain, secrets) { prefs(c).edit().remove(PLAIN_MOCHI_KEY).apply() }
        if (key.isNotEmpty()) mochiKeyCache = key // an unreadable Keystore is asked again on the next beat
        return key
    }

    @Synchronized
    fun saveMochiKey(c: Context, v: String) {
        val key = v.trim()
        mochiKeyCache = key
        // The old plain copy goes only once the encrypted one is known to read back.
        if (storedEncrypted(key, KeystoreSecrets(c))) prefs(c).edit().remove(PLAIN_MOCHI_KEY).apply()
        else prefs(c).edit().putString(PLAIN_MOCHI_KEY, key).apply()
    }

    private const val PLAIN_MOCHI_KEY = "mochiKey"

    /** Read on every presence beat: kept here so the Keystore is not asked each time. */
    private var mochiKeyCache: String? = null
}

/** Saved encrypted, and read back the same. False when the Keystore fails, so the caller keeps what it has. */
internal fun storedEncrypted(key: String, secrets: Secrets): Boolean =
    runCatching { secrets.put(SecretNames.MOCHI_KEY, key); secrets.get(SecretNames.MOCHI_KEY) == key }.getOrDefault(false)

/** The key, moving one that an older version left in plain preferences ([plain]) into [secrets]. */
internal fun migratedKey(plain: String?, secrets: Secrets, dropPlain: () -> Unit): String {
    if (plain == null) return runCatching { secrets.get(SecretNames.MOCHI_KEY) }.getOrNull() ?: ""
    if (storedEncrypted(plain, secrets)) dropPlain()
    return plain
}

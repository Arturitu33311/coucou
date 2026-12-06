//! Keeps the screen on while the desktop video plays, with GNOME's own inhibitor: unlike faking activity, it
//! leaves the idle time alone, so the computer does not look in use (presence.rs).

#[cfg(target_os = "linux")]
pub fn set(on: bool) {
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::Mutex;
    use zbus::blocking::Connection;

    const BUS: &str = "org.gnome.SessionManager";
    const PATH: &str = "/org/gnome/SessionManager";
    /// gnome-session's flag for "do not mark the session idle".
    const IDLE: u32 = 8;
    static WANT: AtomicBool = AtomicBool::new(false);
    static HELD: Mutex<Option<(Connection, u32)>> = Mutex::new(None);

    WANT.store(on, Ordering::SeqCst);
    // off the async runtime; whichever of these runs last leaves what was asked last
    std::thread::spawn(|| {
        let Ok(mut held) = HELD.lock() else { return };
        let want = WANT.load(Ordering::SeqCst);
        if want && held.is_none() {
            // not GNOME, or no bus: the screen follows the system's own timer
            let Ok(c) = Connection::session() else { return };
            let cookie = c
                .call_method(Some(BUS), PATH, Some(BUS), "Inhibit", &("coucou", 0u32, "Playing a video", IDLE))
                .and_then(|r| r.body().deserialize::<u32>());
            if let Ok(cookie) = cookie {
                *held = Some((c, cookie));
            }
        } else if !want {
            if let Some((c, cookie)) = held.take() {
                let _ = c.call_method(Some(BUS), PATH, Some(BUS), "Uninhibit", &(cookie,));
            }
        }
    });
}

#[cfg(not(target_os = "linux"))]
pub fn set(_on: bool) {}

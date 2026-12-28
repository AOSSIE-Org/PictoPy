//! Linux dark-mode detection for the webview.
//!
//! WebKitGTK answers `prefers-color-scheme` from GTK 3 settings, which never
//! read the freedesktop `color-scheme` key that GNOME 42+ and KDE use for dark
//! mode. This mirrors the XDG portal's value into GTK, so the frontend's
//! "System" theme sees the real desktop preference.

use std::thread;

use tauri::{AppHandle, Theme};
use zbus::blocking::{Connection, Proxy};
use zbus::zvariant::{OwnedValue, Value};

const PORTAL_DESTINATION: &str = "org.freedesktop.portal.Desktop";
const PORTAL_PATH: &str = "/org/freedesktop/portal/desktop";
const SETTINGS_INTERFACE: &str = "org.freedesktop.portal.Settings";
const APPEARANCE_NAMESPACE: &str = "org.freedesktop.appearance";
const COLOR_SCHEME_KEY: &str = "color-scheme";
/// The portal's value for "prefer dark"; 0 is no preference, 2 prefer light.
const PREFER_DARK: u32 = 1;

pub fn spawn_color_scheme_watch(app: AppHandle) {
    // The blocking zbus API keeps this off the async runtime; the thread just
    // waits on the bus for the life of the app.
    let spawned = thread::Builder::new()
        .name("system-theme".into())
        .spawn(move || {
            if let Err(e) = watch_color_scheme(&app) {
                eprintln!("[SYSTEM_THEME] Desktop color scheme unavailable: {e}");
            }
        });

    if let Err(e) = spawned {
        eprintln!("[SYSTEM_THEME] Could not start the watcher thread: {e}");
    }
}

fn watch_color_scheme(app: &AppHandle) -> zbus::Result<()> {
    let connection = Connection::session()?;
    let proxy = Proxy::new(
        &connection,
        PORTAL_DESTINATION,
        PORTAL_PATH,
        SETTINGS_INTERFACE,
    )?;

    // Subscribe before reading, so a switch in between is not missed.
    let changes = proxy.receive_signal_with_args(
        "SettingChanged",
        &[(0, APPEARANCE_NAMESPACE), (1, COLOR_SCHEME_KEY)],
    )?;

    let initial = read_color_scheme(&proxy)?;
    println!("[SYSTEM_THEME] Desktop color scheme: {initial:?}");
    apply_color_scheme(app, &initial);

    for message in changes {
        match message.body().deserialize::<(String, String, OwnedValue)>() {
            Ok((_, _, value)) => apply_color_scheme(app, &value),
            Err(e) => eprintln!("[SYSTEM_THEME] Unreadable SettingChanged signal: {e}"),
        }
    }

    Ok(())
}

fn read_color_scheme(proxy: &Proxy) -> zbus::Result<OwnedValue> {
    let key = (APPEARANCE_NAMESPACE, COLOR_SCHEME_KEY);
    // ReadOne arrived in xdg-desktop-portal 1.17; older portals (Debian 12)
    // only have the deprecated Read.
    proxy
        .call("ReadOne", &key)
        .or_else(|_| proxy.call("Read", &key))
}

fn apply_color_scheme(app: &AppHandle, value: &Value) {
    let theme = match color_scheme(value) {
        Some(PREFER_DARK) => Some(Theme::Dark),
        _ => None,
    };
    app.set_theme(theme);
}

/// `Read` wraps the value in an extra variant that `ReadOne` does not.
fn color_scheme(value: &Value) -> Option<u32> {
    match value {
        Value::U32(scheme) => Some(*scheme),
        Value::Value(inner) => color_scheme(inner),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_a_plain_value() {
        assert_eq!(color_scheme(&Value::U32(1)), Some(1));
    }

    #[test]
    fn unwraps_the_nested_variant_from_read() {
        let nested = Value::Value(Box::new(Value::U32(2)));
        assert_eq!(color_scheme(&nested), Some(2));
    }

    #[test]
    fn ignores_unexpected_types() {
        assert_eq!(color_scheme(&Value::Str("dark".into())), None);
    }
}

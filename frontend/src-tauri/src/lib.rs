// Umi's desktop shell (Tauri 2).
// Stage E (S2, design E2): clicks around her pass through to the desktop. The window ignores the mouse except
// over the boxes the page sends (her figure in thin rows, the bubble, the hover buttons). A 50 ms timer compares the
// cursor with them, so the window starts taking clicks again as soon as the cursor is over her.
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde::Deserialize;
use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, WebviewWindow, WindowEvent};
use tauri_plugin_autostart::{MacosLauncher, ManagerExt};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

/// A box in CSS pixels, from the window's top-left corner.
#[derive(Clone, Copy, Debug, Deserialize, PartialEq)]
pub struct HitBox {
  pub x: f64,
  pub y: f64,
  pub width: f64,
  pub height: f64,
}

#[derive(Default)]
struct HitBoxes(Arc<Mutex<Vec<HitBox>>>);

/// S6: started by Windows at login (``--asleep``): the page puts her to sleep as soon as it connects.
#[tauri::command]
fn started_asleep() -> bool {
  std::env::args().any(|a| a == "--asleep")
}

/// The page tells where clicks should reach her. An empty list means the whole window takes clicks.
#[tauri::command]
fn set_hit_boxes(boxes: Vec<HitBox>, state: tauri::State<'_, HitBoxes>) {
  if let Ok(mut held) = state.0.lock() {
    *held = boxes;
  }
}

/// The key that turns her mic on or off from any window, such as "Control+Alt+KeyM" (frontend/src/lib/mutekey.ts); ""
/// for none. It replaces the one before. Windows gives a key to one app only: an error when another app has it.
#[tauri::command]
fn set_mute_key(app: AppHandle, key: String) -> Result<(), String> {
  let keys = app.global_shortcut();
  keys.unregister_all().map_err(|err| err.to_string())?;
  if key.is_empty() {
    return Ok(());
  }
  keys
    .on_shortcut(key.as_str(), |app, _, event| {
      if event.state == ShortcutState::Pressed {
        let _ = app.emit_to("main", "tray", "mute-key"); // the page holds the mic; her window stays as it is
      }
    })
    .map_err(|err| err.to_string())
}

/// Is the point (CSS pixels from the window's corner) inside one of the boxes? No boxes: everywhere is inside.
pub fn inside(boxes: &[HitBox], x: f64, y: f64) -> bool {
  boxes.is_empty()
    || boxes
      .iter()
      .any(|b| x >= b.x && x < b.x + b.width && y >= b.y && y < b.y + b.height)
}

fn watch_cursor(window: WebviewWindow, boxes: Arc<Mutex<Vec<HitBox>>>) {
  std::thread::spawn(move || {
    let mut ignoring = false;
    loop {
      std::thread::sleep(Duration::from_millis(50));
      let (Ok(cursor), Ok(corner), Ok(scale)) =
        (window.cursor_position(), window.outer_position(), window.scale_factor())
      else {
        continue; // the window is going away, or hidden
      };
      let x = (cursor.x - corner.x as f64) / scale;
      let y = (cursor.y - corner.y as f64) / scale;
      let over_her = match boxes.lock() {
        Ok(held) => inside(&held, x, y),
        Err(_) => true,
      };
      if over_her == ignoring {
        ignoring = !over_her;
        let _ = window.set_ignore_cursor_events(ignoring);
      }
    }
  });
}

// Stage E (S5, design E6): the app starts umi-run when nothing answers on its status port, and stops it on Quit
// only if it started it. umi-run's job object then stops the core and llama-server. A fixed command and folder:
// <repo>\backend\.venv\Scripts\pythonw.exe -m umi.run, in <repo>\backend. The repo is where the app was built
// from, or UMI_HOME. In a copy made by the installer for other PCs (tools/installer) it is the folder of umi.exe.
#[derive(Default)]
struct UmiRun(Mutex<Option<Child>>);

const STATUS_PORT: u16 = 8766;

/// Where this was built. Empty in the installer's build (tools/installer/build.ps1): that copy runs from its own
/// folder, and the program shouldn't name the folders of the PC it was built on.
const BUILD_DIR: &str = match option_env!("UMI_INSTALLER_BUILD") {
  Some(_) => "",
  None => env!("CARGO_MANIFEST_DIR"),
};

/// The install folder, when this copy came from the installer: it has setup\setup.ps1 next to umi.exe.
fn installed_home() -> Option<PathBuf> {
  if cfg!(debug_assertions) {
    return None; // tauri dev runs from target\debug
  }
  let home = std::env::current_exe().ok()?.parent()?.to_path_buf();
  home.join("setup").join("setup.ps1").is_file().then_some(home)
}

fn repo_dir() -> PathBuf {
  std::env::var_os("UMI_HOME")
    .map(PathBuf::from)
    .or_else(installed_home)
    .unwrap_or_else(|| PathBuf::from(BUILD_DIR).join("..").join(".."))
}

/// The setup finished for this version: done.txt is a copy of version.txt that setup.ps1 leaves at the end.
fn setup_done(home: &Path) -> bool {
  let read = |name: &str| std::fs::read_to_string(home.join("setup").join(name)).ok();
  match (read("version.txt"), read("done.txt")) {
    (Some(version), Some(done)) => version.trim() == done.trim(),
    _ => false,
  }
}

/// First start of an installed copy: open the setup in its own console window (a fixed command) and leave. The setup
/// starts the app again when it is done.
fn needs_setup() -> bool {
  let Some(home) = installed_home() else { return false };
  if std::env::var_os("UMI_HOME").is_some() || setup_done(&home) {
    return false;
  }
  let mut command = Command::new("powershell.exe");
  command
    .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])
    .arg(home.join("setup").join("setup.ps1"))
    .current_dir(&home);
  #[cfg(windows)]
  {
    use std::os::windows::process::CommandExt;
    const CREATE_NEW_CONSOLE: u32 = 0x0000_0010;
    command.creation_flags(CREATE_NEW_CONSOLE);
  }
  if let Err(err) = command.spawn() {
    log::error!("couldn't open the setup: {err}");
  }
  true
}

fn umi_run_answers() -> bool {
  let addr = SocketAddr::from(([127, 0, 0, 1], STATUS_PORT));
  TcpStream::connect_timeout(&addr, Duration::from_millis(500)).is_ok()
}

/// umi-run's state ("running", "paused"...) from the body of GET /status, or None when it can't be read.
fn state_in(reply: &str) -> Option<String> {
  let body = reply.split_once("\r\n\r\n")?.1;
  let status: serde_json::Value = serde_json::from_str(body.trim()).ok()?;
  Some(status.get("state")?.as_str()?.to_string())
}

fn umi_run_state() -> Option<String> {
  let addr = SocketAddr::from(([127, 0, 0, 1], STATUS_PORT));
  let mut stream = TcpStream::connect_timeout(&addr, Duration::from_millis(500)).ok()?;
  stream.set_read_timeout(Some(Duration::from_secs(2))).ok()?;
  stream.write_all(b"GET /status HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n").ok()?;
  let mut reply = String::new();
  stream.take(16 * 1024).read_to_string(&mut reply).ok()?;
  state_in(&reply)
}

/// What to do with her window when umi-run's state is read.
#[derive(Debug, PartialEq)]
enum Turn {
  Hide,
  Show,
  Leave,
}

/// Hide her when a game starts, and bring her back after it, but only if the game is what hid her. She is hidden once
/// per game: if he shows her from the tray during it, she stays.
fn on_state(paused: bool, was_paused: bool, visible: bool, hidden_by_game: bool) -> Turn {
  match (paused, was_paused) {
    (true, false) if visible => Turn::Hide,
    (false, true) if hidden_by_game && !visible => Turn::Show,
    _ => Turn::Leave,
  }
}

/// T7 (G3): while a game runs her window is hidden, so nothing of hers is over the game or takes its clicks (friend's
/// test, 2026-12-30). Done here and not in the page: a hidden page's timers can slow down to one a minute.
fn watch_games(window: WebviewWindow) {
  std::thread::spawn(move || {
    let (mut was_paused, mut hidden_by_game) = (false, false);
    loop {
      std::thread::sleep(Duration::from_secs(2));
      let Some(state) = umi_run_state() else { continue };
      let paused = state == "paused";
      match on_state(paused, was_paused, window.is_visible().unwrap_or(false), hidden_by_game) {
        Turn::Hide => hidden_by_game = window.hide().is_ok(),
        Turn::Show => {
          let _ = window.show();
        }
        Turn::Leave => {}
      }
      if !paused {
        hidden_by_game = false;
      }
      was_paused = paused;
    }
  });
}

fn start_umi_run(app: &AppHandle) {
  if umi_run_answers() {
    log::info!("umi-run is already running: the app leaves it alone on Quit");
    return;
  }
  let backend = repo_dir().join("backend");
  let python = if cfg!(windows) {
    backend.join(".venv").join("Scripts").join("pythonw.exe")
  } else {
    backend.join(".venv").join("bin").join("python")
  };
  let mut command = Command::new(&python);
  command.args(["-m", "umi.run"]).current_dir(&backend);
  if installed_home().is_some() {
    // The setup already downloaded every model: from here on nothing asks the internet for anything.
    command.env("HF_HUB_OFFLINE", "1").env("HF_HUB_DISABLE_TELEMETRY", "1");
    command.env("HF_HOME", repo_dir().join("models").join("hf")).env("PYTHONNOUSERSITE", "1");
  }
  #[cfg(windows)]
  {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    command.creation_flags(CREATE_NO_WINDOW);
  }
  match command.spawn() {
    Ok(child) => {
      log::info!("started umi-run (pid {}) from {}", child.id(), backend.display());
      if let Ok(mut held) = app.state::<UmiRun>().0.lock() {
        *held = Some(child);
      }
    }
    Err(err) => log::error!("couldn't start umi-run with {}: {err}", python.display()),
  }
}

fn stop_umi_run(app: &AppHandle) {
  if let Ok(mut held) = app.state::<UmiRun>().0.lock() {
    if let Some(mut child) = held.take() {
      let _ = child.kill();
      let _ = child.wait();
      log::info!("stopped umi-run");
    }
  }
}

// Stage E (S4, design E7): the tray. Show/Hide and Quit are handled here; Chat, Mic and Sleep/Wake go to the page as a
// "tray" event, since the page holds the chat, the mic and the core connection.
fn tray(app: &AppHandle) -> tauri::Result<()> {
  let item = |id: &str, text: &str| MenuItem::with_id(app, id, text, true, None::<&str>);
  // S6 (W1): off until he turns it on; Windows then starts the app with --asleep.
  let at_login = app.autolaunch().is_enabled().unwrap_or(false);
  let autostart = CheckMenuItem::with_id(app, "autostart", "Start with Windows", true, at_login, None::<&str>)?;
  let menu = Menu::with_items(
    app,
    &[
      &item("show", "Show / hide Umi")?,
      &item("chat", "Chat")?,
      &item("mic", "Mic on / off")?,
      &item("sleep", "Sleep / wake")?,
      &PredefinedMenuItem::separator(app)?,
      &autostart,
      &PredefinedMenuItem::separator(app)?,
      &item("quit", "Quit")?,
    ],
  )?;
  let mut builder = TrayIconBuilder::with_id("umi")
    .tooltip("Umi")
    .menu(&menu)
    .show_menu_on_left_click(false)
    .on_menu_event(move |app, event| match event.id().as_ref() {
      "show" => toggle_window(app),
      "autostart" => {
        let launcher = app.autolaunch();
        let on = !launcher.is_enabled().unwrap_or(false);
        let done = if on { launcher.enable() } else { launcher.disable() };
        if let Err(err) = done {
          log::error!("start with Windows: {err}");
        }
        let _ = autostart.set_checked(launcher.is_enabled().unwrap_or(false));
      }
      "quit" => app.exit(0),
      other => {
        show_window(app);
        let _ = app.emit_to("main", "tray", other.to_string());
      }
    })
    .on_tray_icon_event(|tray, event| {
      // The icon fires on mouse down and up (CLAUDE.md gotcha): act on the left button's Up only.
      if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
        show_window(tray.app_handle());
      }
    });
  if let Some(icon) = app.default_window_icon() {
    builder = builder.icon(icon.clone());
  }
  builder.build(app)?;
  Ok(())
}

fn show_window(app: &AppHandle) {
  if let Some(window) = app.get_webview_window("main") {
    let _ = window.show();
    let _ = window.set_focus();
  }
}

fn toggle_window(app: &AppHandle) {
  if let Some(window) = app.get_webview_window("main") {
    if window.is_visible().unwrap_or(false) {
      let _ = window.hide();
    } else {
      show_window(app);
    }
  }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
  if needs_setup() {
    return;
  }
  tauri::Builder::default()
    .manage(HitBoxes::default())
    .manage(UmiRun::default())
    .plugin(tauri_plugin_autostart::init(MacosLauncher::LaunchAgent, Some(vec!["--asleep"])))
    .plugin(tauri_plugin_global_shortcut::Builder::new().build())
    .invoke_handler(tauri::generate_handler![set_hit_boxes, set_mute_key, started_asleep])
    .setup(|app| {
      if cfg!(debug_assertions) {
        app.handle().plugin(
          tauri_plugin_log::Builder::default()
            .level(log::LevelFilter::Info)
            .build(),
        )?;
      }
      if let Some(window) = app.get_webview_window("main") {
        let boxes = app.state::<HitBoxes>().0.clone();
        watch_games(window.clone());
        watch_cursor(window, boxes);
      }
      tray(app.handle())?;
      start_umi_run(app.handle());
      Ok(())
    })
    .on_window_event(|window, event| {
      // T3: closing her window (Alt+F4) hides her to the tray; Quit in the tray ends the app.
      if let WindowEvent::CloseRequested { api, .. } = event {
        api.prevent_close();
        let _ = window.hide();
      }
    })
    .build(tauri::generate_context!())
    .expect("error while building tauri application")
    .run(|app, event| {
      if let tauri::RunEvent::Exit = event {
        stop_umi_run(app);
      }
    });
}

#[cfg(test)]
mod tests {
  use super::*;

  #[test]
  fn a_game_hides_her_and_its_end_brings_her_back() {
    assert_eq!(on_state(true, false, true, false), Turn::Hide);
    assert_eq!(on_state(true, true, false, true), Turn::Leave);
    assert_eq!(on_state(false, true, false, true), Turn::Show);
    // he had hidden her himself: she stays hidden after the game
    assert_eq!(on_state(true, false, false, false), Turn::Leave);
    assert_eq!(on_state(false, true, false, false), Turn::Leave);
    // he showed her from the tray during the game: she isn't hidden again
    assert_eq!(on_state(true, true, true, true), Turn::Leave);
    assert_eq!(on_state(false, false, true, false), Turn::Leave);
  }

  #[test]
  fn reads_the_state_from_umi_run() {
    let reply = "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\n\r\n{\"state\":\"paused\",\"reason\":null,\"game\":\"a.exe\"}";
    assert_eq!(state_in(reply).as_deref(), Some("paused"));
    assert_eq!(state_in("HTTP/1.1 500 Internal Server Error\r\n\r\noops"), None);
    assert_eq!(state_in(""), None);
  }

  #[test]
  fn the_shell_knows_the_names_the_page_gives_the_mute_key() {
    use tauri_plugin_global_shortcut::Shortcut;
    for key in ["Control+Alt+KeyM", "Alt+Shift+Digit3", "Control+F24", "Pause", "ScrollLock"] {
      assert!(key.parse::<Shortcut>().is_ok(), "{key}");
    }
  }

  #[test]
  fn clicks_reach_her_only_inside_a_box() {
    let her = HitBox { x: 60.0, y: 40.0, width: 200.0, height: 420.0 };
    assert!(inside(&[her], 100.0, 100.0));
    assert!(!inside(&[her], 10.0, 100.0));
    assert!(!inside(&[her], 100.0, 470.0));
    assert!(inside(&[], 0.0, 0.0)); // no boxes yet: the whole window takes clicks
  }

  #[test]
  fn the_setup_runs_until_it_is_done_for_this_version() {
    let home = std::env::temp_dir().join(format!("umi-setup-test-{}", std::process::id()));
    let setup = home.join("setup");
    std::fs::create_dir_all(&setup).unwrap();
    std::fs::write(setup.join("version.txt"), "2\n").unwrap();
    assert!(!setup_done(&home)); // never ran
    std::fs::write(setup.join("done.txt"), "1\r\n").unwrap();
    assert!(!setup_done(&home)); // ran for an older version
    std::fs::write(setup.join("done.txt"), "2\r\n").unwrap();
    assert!(setup_done(&home));
    std::fs::remove_dir_all(&home).unwrap();
  }
}

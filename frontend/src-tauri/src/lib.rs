// Umi's desktop shell (Tauri 2).
// Stage E (S2, design E2): clicks around her pass through to the desktop. The window ignores the mouse except
// over the boxes the page sends (her figure, the bubble, the hover buttons, the chat). A 50 ms timer compares the
// cursor with them, so the window starts taking clicks again as soon as the cursor is over her.
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde::Deserialize;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, WebviewWindow, WindowEvent};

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

/// The page tells where clicks should reach her. An empty list means the whole window takes clicks.
#[tauri::command]
fn set_hit_boxes(boxes: Vec<HitBox>, state: tauri::State<'_, HitBoxes>) {
  if let Ok(mut held) = state.0.lock() {
    *held = boxes;
  }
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

// Stage E (S4, design E7): the tray. Show/Hide and Quit are handled here; Chat, Mic and Sleep/Wake go to the page as a
// "tray" event, since the page holds the chat, the mic and the core connection.
fn tray(app: &AppHandle) -> tauri::Result<()> {
  let item = |id: &str, text: &str| MenuItem::with_id(app, id, text, true, None::<&str>);
  let menu = Menu::with_items(
    app,
    &[
      &item("show", "Show / hide Umi")?,
      &item("chat", "Chat")?,
      &item("mic", "Mic on / off")?,
      &item("sleep", "Sleep / wake")?,
      &PredefinedMenuItem::separator(app)?,
      &item("quit", "Quit")?,
    ],
  )?;
  let mut builder = TrayIconBuilder::with_id("umi")
    .tooltip("Umi")
    .menu(&menu)
    .show_menu_on_left_click(false)
    .on_menu_event(|app, event| match event.id().as_ref() {
      "show" => toggle_window(app),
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
  tauri::Builder::default()
    .manage(HitBoxes::default())
    .invoke_handler(tauri::generate_handler![set_hit_boxes])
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
        watch_cursor(window, boxes);
      }
      tray(app.handle())?;
      Ok(())
    })
    .on_window_event(|window, event| {
      // T3: closing her window (Alt+F4) hides her to the tray; Quit in the tray ends the app.
      if let WindowEvent::CloseRequested { api, .. } = event {
        api.prevent_close();
        let _ = window.hide();
      }
    })
    .run(tauri::generate_context!())
    .expect("error while building tauri application");
}

#[cfg(test)]
mod tests {
  use super::*;

  #[test]
  fn clicks_reach_her_only_inside_a_box() {
    let her = HitBox { x: 60.0, y: 40.0, width: 200.0, height: 420.0 };
    assert!(inside(&[her], 100.0, 100.0));
    assert!(!inside(&[her], 10.0, 100.0));
    assert!(!inside(&[her], 100.0, 470.0));
    assert!(inside(&[], 0.0, 0.0)); // no boxes yet: the whole window takes clicks
  }
}

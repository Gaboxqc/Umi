// Umi's desktop shell (Tauri 2).
// Stage E (S2, design E2): clicks around her pass through to the desktop. The window ignores the mouse except
// over the boxes the page sends (her figure, the bubble, the hover buttons, the chat). A 50 ms timer compares the
// cursor with them, so the window starts taking clicks again as soon as the cursor is over her.
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde::Deserialize;
use tauri::{Manager, WebviewWindow};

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
      Ok(())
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

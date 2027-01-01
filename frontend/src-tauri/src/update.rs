// Umi updates herself (installed copies only: tools/installer). In the background she asks GitHub for the newest
// release, downloads its installer into data\update and keeps it there. It is installed only when the user clicks
// "Update now" in the chat or the tray item (Gabox's choice, 2026-12-31); then the app opens again by itself.
//
// Tauri's updater checks each file against the public key in tauri.conf.json, for exactly the version announced, after
// the download and again just before it runs. The private key never leaves the PC that builds the releases.
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use tauri::menu::MenuItem;
use tauri::{AppHandle, Emitter, Manager, Wry};
use tauri_plugin_updater::{Update, UpdaterExt};

const INSTALLER: &str = "umi-setup.exe";
const RELEASE: &str = "latest.json"; // what GitHub announced, with the installer's signature

const CHECK_EVERY: Duration = Duration::from_secs(6 * 3600);
const FIRST_RETRY: Duration = Duration::from_secs(5 * 60); // Windows logs in before the network is up

/// The version that is downloaded and waiting, and the tray item that installs it.
#[derive(Default)]
pub struct Ready {
  version: Mutex<Option<String>>,
  item: Mutex<Option<MenuItem<Wry>>>,
}

fn folder() -> Option<PathBuf> {
  if std::env::var_os("UMI_HOME").is_some() {
    return None; // it runs the core of another folder: not this install
  }
  Some(crate::installed_home()?.join("data").join("update"))
}

/// Call once, when the app starts: offers the update that is already downloaded, and starts looking for newer ones.
pub fn start(app: &AppHandle) -> tauri::Result<()> {
  let Some(folder) = folder() else { return Ok(()) };
  app.plugin(tauri_plugin_updater::Builder::new().build())?;
  if let Some((update, _)) = waiting(app, &folder) {
    log::info!("update: {} is waiting for a click (this is {})", update.version, update.current_version);
    offer(app, Some(&update.version));
  }
  let app = app.clone();
  std::thread::spawn(move || {
    let mut retry = FIRST_RETRY;
    loop {
      let wait = match tauri::async_runtime::block_on(look(&app, &folder)) {
        Ok(()) => {
          retry = FIRST_RETRY;
          CHECK_EVERY
        }
        Err(err) => {
          log::warn!("update: couldn't look for a new version: {err}");
          let wait = retry;
          retry = (retry * 2).min(CHECK_EVERY);
          wait
        }
      };
      std::thread::sleep(wait);
    }
  });
  Ok(())
}

/// Ask GitHub for the newest release, and download it unless it is already waiting.
async fn look(app: &AppHandle, folder: &Path) -> Result<(), Box<dyn std::error::Error>> {
  let updater = app.updater_builder().timeout(Duration::from_secs(30)).build()?;
  let Some(mut update) = updater.check().await? else { return Ok(()) };
  if app.state::<Ready>().version.lock().is_ok_and(|v| v.as_deref() == Some(update.version.as_str())) {
    return Ok(());
  }
  update.timeout = Some(Duration::from_secs(30 * 60));
  let installer = update.download(|_, _| {}, || {}).await?;
  keep(folder, &installer, &serde_json::to_vec(&update.raw_json)?)?;
  log::info!("update: {} is downloaded (this is {})", update.version, update.current_version);
  offer(app, Some(&update.version));
  Ok(())
}

/// The downloaded update, if it is newer than this copy and its signature is right. Anything else is removed.
fn waiting(app: &AppHandle, folder: &Path) -> Option<(Update, Vec<u8>)> {
  let installer = std::fs::read(folder.join(INSTALLER)).ok()?;
  let release = std::fs::read(folder.join(RELEASE)).ok()?;
  let checked = || -> Result<Option<Update>, Box<dyn std::error::Error>> {
    let update = app.updater()?.restore_update(serde_json::from_slice(&release)?)?;
    if let Some(update) = &update {
      update.verify(&installer)?;
    }
    Ok(update)
  };
  match checked() {
    Ok(Some(update)) => return Some((update, installer)),
    Ok(None) => log::info!("update: done, this is {}", app.package_info().version),
    Err(err) => log::error!("update: the downloaded one can't be used: {err}"),
  }
  for name in [INSTALLER, RELEASE] {
    let _ = std::fs::remove_file(folder.join(name));
  }
  None
}

/// Write both files; the release goes last, so a half-written pair is never taken for a complete one.
fn keep(folder: &Path, installer: &[u8], release: &[u8]) -> std::io::Result<()> {
  std::fs::create_dir_all(folder)?;
  let _ = std::fs::remove_file(folder.join(RELEASE));
  std::fs::write(folder.join(INSTALLER), installer)?;
  std::fs::write(folder.join(RELEASE), release)
}

/// Runs the installer and ends the app; it opens again when the installer is done. Returns only when it fails.
fn install(app: &AppHandle, update: &Update, installer: &[u8]) -> tauri_plugin_updater::Result<()> {
  crate::stop_umi_run(app);
  update.install(installer)
}

/// Show the version that can be installed, or take the offer back (None).
fn offer(app: &AppHandle, version: Option<&str>) {
  let state = app.state::<Ready>();
  if let Ok(mut held) = state.version.lock() {
    *held = version.map(str::to_string);
  }
  show_item(app, &state);
  let _ = app.emit("update-ready", version); // to every window: hers, and the setup's
}

/// The tray's item: her version, greyed out until there is something to install.
pub fn tray_item(app: &AppHandle) -> tauri::Result<MenuItem<Wry>> {
  let item = MenuItem::with_id(app, "update", format!("Umi {}", app.package_info().version), false, None::<&str>)?;
  let state = app.state::<Ready>();
  if let Ok(mut held) = state.item.lock() {
    *held = Some(item.clone());
  }
  show_item(app, &state);
  Ok(item)
}

fn show_item(app: &AppHandle, state: &Ready) {
  let version = state.version.lock().ok().and_then(|v| v.clone());
  if let Ok(held) = state.item.lock() {
    if let Some(item) = held.as_ref() {
      let _ = item.set_enabled(version.is_some());
      let _ = item.set_text(match version {
        Some(version) => format!("Update to {version} now"),
        None => format!("Umi {}", app.package_info().version),
      });
    }
  }
}

/// The page asks when it loads; later ones arrive as the "update-ready" event.
#[tauri::command]
pub fn update_ready(state: tauri::State<'_, Ready>) -> Option<String> {
  state.version.lock().ok()?.clone()
}

/// "Update now" in the chat.
#[tauri::command]
pub fn update_now(app: AppHandle) {
  now(&app);
}

pub fn now(app: &AppHandle) {
  static BUSY: AtomicBool = AtomicBool::new(false); // two quick clicks open one installer
  if BUSY.swap(true, Ordering::SeqCst) {
    return;
  }
  let app = app.clone();
  std::thread::spawn(move || {
    install_now(&app);
    BUSY.store(false, Ordering::SeqCst); // still here: it failed
  });
}

fn install_now(app: &AppHandle) {
  let Some((update, installer)) = folder().and_then(|f| waiting(app, &f)) else {
    offer(app, None); // missing or damaged: the next look downloads it again
    return;
  };
  log::info!("update: installing {} now (this is {})", update.version, update.current_version);
  let was_running = app.state::<crate::UmiRun>().0.lock().is_ok_and(|child| child.is_some());
  if let Err(err) = install(app, &update, &installer) {
    log::error!("update: {} didn't install: {err}", update.version);
    if was_running {
      crate::start_umi_run(app); // not when the setup hasn't finished: there is nothing to start yet
    }
  }
}

#[cfg(test)]
mod tests {
  use super::*;

  fn temp(name: &str) -> PathBuf {
    let folder = std::env::temp_dir().join(format!("umi-update-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&folder);
    folder
  }

  #[test]
  fn a_newer_download_replaces_the_one_waiting() {
    let folder = temp("keep");
    keep(&folder, b"old", b"{\"version\":\"0.2.0\"}").unwrap();
    keep(&folder, b"new", b"{\"version\":\"0.2.1\"}").unwrap();
    assert_eq!(std::fs::read(folder.join(INSTALLER)).unwrap(), b"new");
    assert_eq!(std::fs::read(folder.join(RELEASE)).unwrap(), b"{\"version\":\"0.2.1\"}");
    std::fs::remove_dir_all(&folder).unwrap();
  }
}

// The first start on another PC, in a window (tools/installer/setup): while setup\done.txt is missing or old, umi.exe
// shows only this window. setup.ps1 does the work, hidden, and tells what happens in "@umi {json}" lines, which go to
// the page (src/Setup.tsx) as "setup" events; everything else it prints goes to data\logs\setup.log. Closing the
// window stops it all: the next start goes on from there.
use std::fs::{File, OpenOptions};
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};

use serde_json::{Value, json};
use tauri::{AppHandle, Context, Emitter};

const LABEL: &str = "setup";
const EVENT: &str = "setup";

struct Setup {
  home: PathBuf,
  running: Arc<Mutex<bool>>,
}

/// The setup finished for this version: done.txt is a copy of version.txt that setup.ps1 leaves at the end.
pub fn done(home: &Path) -> bool {
  let read = |name: &str| std::fs::read_to_string(home.join("setup").join(name)).ok();
  match (read("version.txt"), read("done.txt")) {
    (Some(version), Some(done)) => version.trim() == done.trim(),
    _ => false,
  }
}

/// What a line of the setup is for the page: one of its events, or a line for the details.
fn event_in(line: &str) -> Value {
  line
    .strip_prefix("@umi ")
    .and_then(|event| serde_json::from_str::<Value>(event).ok())
    .filter(|event| event.get("t").is_some_and(Value::is_string))
    .unwrap_or_else(|| json!({ "t": "log", "text": line }))
}

/// Starts setup.ps1, or does nothing if it is running. The answers go through the environment, never in a command line.
#[tauri::command]
fn setup_start(app: AppHandle, state: tauri::State<'_, Setup>, name: Option<String>, face: Option<bool>) -> Result<(), String> {
  let mut running = state.running.lock().map_err(|e| e.to_string())?;
  if *running {
    return Ok(());
  }
  let mut command = Command::new("powershell.exe");
  command
    .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])
    .arg(state.home.join("setup").join("setup.ps1"))
    .args(["-Window", "-NoStart"])
    .current_dir(&state.home)
    .env_remove("PSModulePath") // opened from PowerShell 7, its modules would hide Windows PowerShell's own
    .env("UMI_SETUP_NAME", name.unwrap_or_default())
    .env("UMI_SETUP_FACE", face.map_or("", |yes| if yes { "yes" } else { "no" }))
    .stdin(Stdio::null())
    .stdout(Stdio::piped())
    .stderr(Stdio::piped());
  #[cfg(windows)]
  {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    command.creation_flags(CREATE_NO_WINDOW);
  }
  let child = command.spawn().map_err(|e| e.to_string())?;
  #[cfg(windows)]
  job::dies_with_us(&child);
  *running = true;
  let (running, log) = (state.running.clone(), open_log(&state.home));
  std::thread::spawn(move || {
    let code = follow(child, log, |event| {
      let _ = app.emit_to(LABEL, EVENT, event);
    });
    if let Ok(mut running) = running.lock() {
      *running = false;
    }
    let _ = app.emit_to(LABEL, EVENT, json!({ "t": "end", "code": code }));
  });
  Ok(())
}

/// Reads the setup's output to its end, line by line. Returns its exit code.
fn follow(mut child: Child, log: Option<File>, tell: impl Fn(Value) + Sync) -> Option<i32> {
  let (out, err) = (child.stdout.take(), child.stderr.take());
  let (log, tell) = (Mutex::new(log), &tell);
  let read = |pipe: Option<Box<dyn Read + Send>>| {
    let Some(pipe) = pipe else { return };
    for line in BufReader::new(pipe).split(b'\n').map_while(Result::ok) {
      let line = String::from_utf8_lossy(&line);
      let line = line.trim_end();
      if line.is_empty() {
        continue;
      }
      let event = event_in(line);
      if event["t"] != "bytes" {
        if let Ok(mut log) = log.lock() {
          if let Some(file) = log.as_mut() {
            let _ = writeln!(file, "{line}");
          }
        }
      }
      tell(event);
    }
  };
  std::thread::scope(|threads| {
    threads.spawn(|| read(err.map(|e| Box::new(e) as Box<dyn Read + Send>)));
    read(out.map(|o| Box::new(o) as Box<dyn Read + Send>));
  });
  child.wait().ok()?.code()
}

fn log_path(home: &Path) -> PathBuf {
  home.join("data").join("logs").join("setup.log")
}

fn open_log(home: &Path) -> Option<File> {
  let path = log_path(home);
  std::fs::create_dir_all(path.parent()?).ok()?;
  OpenOptions::new().create(true).append(true).open(path).ok()
}

/// Opens one of the pages the setup names, or its log. The page says which, never where.
#[tauri::command]
fn setup_open(state: tauri::State<'_, Setup>, what: &str) -> Result<(), String> {
  let mut command = match what {
    "mao" => page("https://www.live2d.com/eula/live2d-free-material-license-agreement_en.html"),
    "drivers" => page("https://www.nvidia.com/drivers"),
    "log" => {
      let mut notepad = Command::new("notepad.exe");
      notepad.arg(log_path(&state.home));
      notepad
    }
    _ => return Err(format!("nothing to open: {what}")),
  };
  command.spawn().map(|_| ()).map_err(|e| e.to_string())
}

fn page(address: &str) -> Command {
  let mut command = Command::new("explorer.exe");
  command.arg(address);
  command
}

/// The setup is done: start again, now as Umi.
#[tauri::command]
fn setup_finish(app: AppHandle) {
  app.restart();
}

/// Shows the setup instead of Umi. Returns when its window is closed.
pub fn run(home: PathBuf, mut context: Context) {
  // The chat's window with other words. Its browser arguments must stay the same: Umi starts right after this one with
  // the same browser folder, and WebView2 refuses two sets of arguments there.
  let windows = &mut context.config_mut().app.windows;
  windows.retain(|w| w.label == "chat");
  for window in windows.iter_mut() {
    window.label = LABEL.into();
    window.title = "Umi setup".into();
    (window.width, window.height) = (600.0, 700.0);
    (window.min_width, window.min_height) = (Some(480.0), Some(560.0));
    window.center = true;
    window.visible = true;
    window.decorations = true;               // the chat draws its own title bar, this page has none
  }
  let app = tauri::Builder::default()
    .manage(Setup { home: home.clone(), running: Arc::default() })
    .manage(crate::UmiRun::default())
    .manage(crate::update::Ready::default())
    .invoke_handler(tauri::generate_handler![
      setup_start,
      setup_open,
      setup_finish,
      crate::update::update_ready,
      crate::update::update_now
    ])
    .setup(move |app| {
      crate::log_to_file(app.handle(), &home)?;
      // There is no chat or tray yet: when the setup stops, its page offers the newer version, so nobody stays stuck
      // in a release whose setup is broken. Without updates the setup goes on.
      if let Err(err) = crate::update::start(app.handle()) {
        log::error!("update: {err}");
      }
      Ok(())
    })
    .build(context)
    .expect("error while building the setup window");
  app.run(|_, _| {});
}

/// setup.ps1 and everything it starts (curl, Python, pip) stop with this program, however it ends. Windows does it: the
/// job is closed when we end, and it takes its processes with it. Plain calls, so no new library.
#[cfg(windows)]
mod job {
  use std::ffi::c_void;
  use std::os::windows::io::AsRawHandle;
  use std::process::Child;

  #[repr(C)]
  #[derive(Default)]
  struct BasicLimits {
    process_time: i64,
    job_time: i64,
    flags: u32,
    min_working_set: usize,
    max_working_set: usize,
    active_processes: u32,
    affinity: usize,
    priority: u32,
    scheduling: u32,
  }

  /// JOBOBJECT_EXTENDED_LIMIT_INFORMATION
  #[repr(C)]
  #[derive(Default)]
  struct Limits {
    basic: BasicLimits,
    io: [u64; 6],
    memory: [usize; 4],
  }

  const EXTENDED_LIMITS: i32 = 9;
  const KILL_ON_JOB_CLOSE: u32 = 0x2000;

  #[link(name = "kernel32")]
  unsafe extern "system" {
    fn CreateJobObjectW(attributes: *const c_void, name: *const u16) -> *mut c_void;
    fn SetInformationJobObject(job: *mut c_void, class: i32, info: *const c_void, size: u32) -> i32;
    fn AssignProcessToJobObject(job: *mut c_void, process: *mut c_void) -> i32;
  }

  pub fn dies_with_us(child: &Child) {
    let limits = Limits { basic: BasicLimits { flags: KILL_ON_JOB_CLOSE, ..Default::default() }, ..Default::default() };
    // SAFETY: the struct has Windows' layout and size, and the child's handle is open while `child` lives. The job's
    // handle is left open on purpose: closing it is what stops the setup.
    unsafe {
      let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
      if job.is_null() {
        return;
      }
      let size = std::mem::size_of::<Limits>() as u32;
      SetInformationJobObject(job, EXTENDED_LIMITS, (&raw const limits).cast(), size);
      AssignProcessToJobObject(job, child.as_raw_handle());
    }
  }

  #[cfg(test)]
  #[test]
  fn the_limits_have_windows_size() {
    assert_eq!(std::mem::size_of::<Limits>(), 144); // 64-bit
  }
}

#[cfg(test)]
mod tests {
  use super::*;

  #[test]
  fn the_setup_runs_until_it_is_done_for_this_version() {
    let home = std::env::temp_dir().join(format!("umi-setup-test-{}", std::process::id()));
    let setup = home.join("setup");
    std::fs::create_dir_all(&setup).unwrap();
    std::fs::write(setup.join("version.txt"), "2\n").unwrap();
    assert!(!done(&home)); // never ran
    std::fs::write(setup.join("done.txt"), "1\r\n").unwrap();
    assert!(!done(&home)); // ran for an older version
    std::fs::write(setup.join("done.txt"), "2\r\n").unwrap();
    assert!(done(&home));
    std::fs::remove_dir_all(&home).unwrap();
  }

  #[test]
  fn tells_events_from_plain_lines() {
    assert_eq!(event_in("@umi {\"t\":\"step\",\"n\":4}"), json!({ "t": "step", "n": 4 }));
    assert_eq!(event_in("  ready"), json!({ "t": "log", "text": "  ready" }));
    assert_eq!(event_in("@umi {broken")["t"], "log");
    assert_eq!(event_in("@umi 3")["t"], "log");
  }
}

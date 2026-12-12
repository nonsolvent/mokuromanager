// A thin shell: it owns the window and passes JSON lines to and from the Python
// manager. All file handling and OCR logic lives in backend/.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::{self, File};
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::Mutex;

use tauri::{Emitter, Manager, RunEvent, State};

#[derive(Default)]
struct Backend {
    stdin: Mutex<Option<ChildStdin>>,
    child: Mutex<Option<Child>>,
    error: Mutex<Option<String>>,
}

fn project_root() -> PathBuf {
    if let Some(root) = std::env::var_os("MOKUROMANAGER_ROOT") {
        return PathBuf::from(root);
    }
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("src-tauri has a parent")
        .to_path_buf()
}

/// The Windows and Mac apps bring Python and the basic packages, so there is nothing to prepare.
#[cfg(any(windows, target_os = "macos"))]
fn bundled_command(app: PathBuf, python: PathBuf, data: PathBuf, config: PathBuf, library: PathBuf) -> Option<(Command, PathBuf)> {
    if !python.exists() {
        return None;
    }
    let mut command = Command::new(python);
    command
        .args(["-m", "mokuro_backend.manager", "--data"])
        .arg(&data)
        .arg("--config")
        .arg(config.join("config.json"))
        .arg("--default-library")
        .arg(library)
        .arg("--uv")
        .arg(app.join(if cfg!(windows) { "uv.exe" } else { "uv" }))
        .env_remove("PYTHONHOME")
        .env("PYTHONPATH", app.join("backend"))
        .env("PYTHONUNBUFFERED", "1")
        // mokuro reads its own files without naming an encoding.
        .env("PYTHONUTF8", "1")
        .env("MOKUROMANAGER_MODELS", data.join("models"))
        .env("HF_HOME", data.join("models").join("huggingface"))
        .env("HF_HUB_DISABLE_SYMLINKS_WARNING", "1");
    Some((command, data))
}

#[cfg(windows)]
fn installed_command() -> Option<(Command, PathBuf)> {
    let app = std::env::current_exe().ok()?.parent()?.to_path_buf();
    let python = app.join("python").join("python.exe");
    let data = PathBuf::from(std::env::var_os("LOCALAPPDATA")?).join("mokuromanager");
    let config = PathBuf::from(std::env::var_os("APPDATA")?).join("mokuromanager");
    let library = PathBuf::from(std::env::var_os("USERPROFILE")?).join("manga");
    bundled_command(app, python, data, config, library)
}

#[cfg(target_os = "macos")]
fn installed_command() -> Option<(Command, PathBuf)> {
    // <name>.app/Contents/MacOS/<program>
    let app = std::env::current_exe().ok()?.parent()?.parent()?.join("Resources");
    let python = app.join("python/bin/python3.11");
    let home = PathBuf::from(std::env::var_os("HOME")?);
    let data = home.join("Library/Application Support/mokuromanager");
    bundled_command(app, python, data.clone(), data, home.join("manga"))
}

/// The AppImage's own start script, which also installs Python when needed.
#[cfg(not(any(windows, target_os = "macos")))]
fn installed_command() -> Option<(Command, PathBuf)> {
    let launcher = std::env::var_os("MOKUROMANAGER_LAUNCHER")?;
    let data = PathBuf::from(std::env::var_os("MOKUROMANAGER_DATA")?);
    let mut command = Command::new("/bin/sh");
    command.arg(launcher);
    Some((command, data))
}

fn project_command() -> Result<(Command, PathBuf), String> {
    let root = project_root();
    let python = root.join("mokurovenv/bin/python");
    let backend_dir = root.join("backend");
    if !python.exists() {
        return Err(format!("Python environment not found at {}", python.display()));
    }

    let mut command = Command::new(&python);
    command
        .args(["-m", "mokuro_backend.manager", "--root"])
        .arg(&root)
        .current_dir(&backend_dir)
        .env("PYTHONPATH", &backend_dir)
        .env("PYTHONUNBUFFERED", "1");
    Ok((command, root.join(".mokuromanager")))
}

fn spawn_backend(app: &tauri::AppHandle) -> Result<(), String> {
    let (mut command, state_dir) = match installed_command() {
        Some(installed) => installed,
        None => project_command()?,
    };
    fs::create_dir_all(&state_dir).map_err(|e| e.to_string())?;
    let log_path = state_dir.join("manager.log");
    let log = File::create(&log_path).map_err(|e| e.to_string())?;

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::from(log))
        .spawn()
        .map_err(|e| format!("Could not start the backend: {e}"))?;

    let stdout = child.stdout.take().ok_or("Backend has no stdout")?;
    let state: State<Backend> = app.state();
    *state.stdin.lock().unwrap() = child.stdin.take();
    *state.child.lock().unwrap() = Some(child);

    let handle = app.clone();
    std::thread::spawn(move || {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            let _ = handle.emit("backend", line);
        }
        let message = format!("The backend stopped unexpectedly. See {}", log_path.display());
        *handle.state::<Backend>().error.lock().unwrap() = Some(message.clone());
        let _ = handle.emit("backend-exit", message);
    });
    Ok(())
}

#[tauri::command]
fn backend_send(line: String, backend: State<Backend>) -> Result<(), String> {
    let mut guard = backend.stdin.lock().unwrap();
    let stdin = guard.as_mut().ok_or("The backend is not running")?;
    stdin
        .write_all(line.as_bytes())
        .and_then(|_| stdin.write_all(b"\n"))
        .and_then(|_| stdin.flush())
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn backend_error(backend: State<Backend>) -> Option<String> {
    backend.error.lock().unwrap().clone()
}

/// Starts the backend again after it failed, e.g. when the first setup had no internet.
#[tauri::command]
fn backend_retry(app: tauri::AppHandle, backend: State<Backend>) -> Result<(), String> {
    if backend.error.lock().unwrap().take().is_none() {
        return Ok(());
    }
    if let Some(mut child) = backend.child.lock().unwrap().take() {
        let _ = child.kill();
        let _ = child.wait();
    }
    spawn_backend(&app).inspect_err(|e| *backend.error.lock().unwrap() = Some(e.clone()))
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .manage(Backend::default())
        .invoke_handler(tauri::generate_handler![backend_send, backend_error, backend_retry])
        .setup(|app| {
            let handle = app.handle().clone();
            if let Err(message) = spawn_backend(&handle) {
                *handle.state::<Backend>().error.lock().unwrap() = Some(message);
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("failed to build the app")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                let backend = app.state::<Backend>();
                // Closing stdin tells the manager to stop its worker and exit.
                backend.stdin.lock().unwrap().take();
                let child = backend.child.lock().unwrap().take();
                if let Some(mut child) = child {
                    std::thread::sleep(std::time::Duration::from_millis(200));
                    if matches!(child.try_wait(), Ok(None)) {
                        let _ = child.kill();
                    }
                    let _ = child.wait();
                }
            }
        });
}

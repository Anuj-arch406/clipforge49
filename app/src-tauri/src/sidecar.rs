//! Python sidecar supervisor.
//!
//! Lifecycle (Architecture §3.2):
//! 1. Pick free port on 127.0.0.1 + random 256-bit token.
//! 2. Spawn `python -m clipforge` with CLIPFORGE_TOKEN env (not argv).
//! 3. Poll GET /health until ready.
//! 4. Expose {baseUrl, token} via get_backend_info.
//! 5. On death → restart with backoff; emit backend://status.
//! 6. On quit → POST /shutdown then kill; Windows Job Object for children.
//!
//! M0 ships the command surface and a development-friendly start path.
//! Full process supervision + Windows Job Object are required for M0-T1/T2
//! and must be verified on a Windows machine (not available in this sandbox).

use rand::RngCore;
use serde::Serialize;
use std::net::TcpListener;
#[cfg(debug_assertions)]
use std::process::{Command, Stdio};
use std::time::Duration;
use tauri::AppHandle;

#[cfg(not(debug_assertions))]
static CHILD: std::sync::Mutex<Option<tauri_plugin_shell::process::CommandChild>> =
    std::sync::Mutex::new(None);

/// Stop the backend when the app closes (release builds).
/// The PyInstaller exe starts a second process, so kill the whole tree.
pub fn stop_sidecar() {
    #[cfg(not(debug_assertions))]
    {
        let pid = CHILD
            .lock()
            .ok()
            .and_then(|mut g| g.take())
            .map(|c| {
                let pid = c.pid();
                let _ = c.kill();
                pid
            });
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const NO_WINDOW: u32 = 0x08000000;
            if let Some(pid) = pid {
                let _ = std::process::Command::new("taskkill")
                    .args(["/F", "/T", "/PID", &pid.to_string()])
                    .creation_flags(NO_WINDOW)
                    .status();
            }
            let _ = std::process::Command::new("taskkill")
                .args(["/F", "/T", "/IM", "clipforge-backend.exe"])
                .creation_flags(NO_WINDOW)
                .status();
        }
        #[cfg(not(windows))]
        let _ = pid;
    }
}

#[derive(Clone, Serialize)]
pub struct BackendInfo {
    #[serde(rename = "baseUrl")]
    pub base_url: String,
    pub token: String,
}

fn free_port() -> Result<u16, String> {
    let listener = TcpListener::bind("127.0.0.1:0").map_err(|e| e.to_string())?;
    let port = listener.local_addr().map_err(|e| e.to_string())?.port();
    drop(listener);
    Ok(port)
}

fn random_token() -> String {
    let mut buf = [0u8; 32];
    rand::thread_rng().fill_bytes(&mut buf);
    buf.iter().map(|b| format!("{:02x}", b)).collect()
}

/// Start the backend.
///
/// Debug builds (`tauri dev`): run `python -m clipforge` from PATH.
/// Release builds (installer / .exe): run the bundled `clipforge-backend`
/// sidecar executable (built by BUILD_EXE.bat with PyInstaller).
pub fn start_sidecar(app: &AppHandle) -> Result<BackendInfo, String> {
    let port = free_port()?;
    let token = random_token();
    let base_url = format!("http://127.0.0.1:{}", port);

    #[cfg(debug_assertions)]
    {
        let _ = app;
        let data_dir = std::env::temp_dir().join("clipforge-tauri-dev");
        let _ = std::fs::create_dir_all(&data_dir);
        let mut cmd = Command::new(if cfg!(windows) { "python" } else { "python3" });
        cmd.arg("-m").arg("clipforge")
            .args(["--host", "127.0.0.1", "--port", &port.to_string()])
            .arg("--data-dir").arg(&data_dir)
            .env("CLIPFORGE_TOKEN", &token)
            .stdout(Stdio::null()).stderr(Stdio::null());
        if let Err(e) = cmd.spawn() {
            eprintln!("clipforge: failed to spawn dev backend: {}", e);
        }
    }

    #[cfg(not(debug_assertions))]
    {
        use tauri::Manager;
        use tauri_plugin_shell::ShellExt;
        let data_dir = app
            .path()
            .app_data_dir()
            .map_err(|e| e.to_string())?;
        std::fs::create_dir_all(&data_dir).map_err(|e| e.to_string())?;
        let sidecar = app
            .shell()
            .sidecar("clipforge-backend")
            .map_err(|e| e.to_string())?
            .args(["--host", "127.0.0.1", "--port", &port.to_string()])
            .args(["--data-dir", &data_dir.to_string_lossy()])
            .env("CLIPFORGE_TOKEN", &token);
        let (rx, child) = sidecar.spawn().map_err(|e| e.to_string())?;
        // Keep the event receiver alive; remember the child so we can stop it on exit.
        std::mem::forget(rx);
        if let Ok(mut guard) = CHILD.lock() {
            *guard = Some(child);
        }
    }

    // Wait for /health so the first UI request succeeds.
    let addr = format!("127.0.0.1:{}", port);
    for _ in 0..100 {
        if std::net::TcpStream::connect_timeout(
            &addr.parse().unwrap(),
            Duration::from_millis(200),
        )
        .is_ok()
        {
            break;
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    Ok(BackendInfo { base_url, token })
}

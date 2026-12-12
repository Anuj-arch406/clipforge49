use std::sync::Mutex;
use tauri::Manager;

mod sidecar;

use sidecar::BackendInfo;

struct AppState {
    backend: Mutex<Option<BackendInfo>>,
}

#[tauri::command]
fn get_backend_info(state: tauri::State<'_, AppState>) -> Result<BackendInfo, String> {
    let guard = state.backend.lock().map_err(|e| e.to_string())?;
    guard
        .clone()
        .ok_or_else(|| "Backend not ready yet".to_string())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .manage(AppState {
            backend: Mutex::new(None),
        })
        .setup(|app| {
            // Spawn Python sidecar on a free port with a random token.
            // Full supervisor (restart, Job Object on Windows) is implemented
            // in sidecar.rs; for M0 we wire the command surface and document
            // the manual verification steps (M0-T1, M0-T2).
            let info = sidecar::start_sidecar(app.handle())?;
            if let Ok(mut guard) = app.state::<AppState>().backend.lock() {
                *guard = Some(info);
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![get_backend_info])
        .build(tauri::generate_context!())
        .expect("error while building CLIPFORGE")
        .run(|_app, event| {
            if let tauri::RunEvent::Exit = event {
                sidecar::stop_sidecar();
            }
        });
}

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

//! Minimal Tauri v2 shell for ReelForge Studio.
//!
//! Responsibilities kept deliberately small and explicit:
//! - pick a free loopback port (no collision with a running Studio),
//! - start the local `reelforge studio` backend as a child process,
//! - wait until it accepts connections, then load the backend-served SPA
//!   (which injects the ephemeral session token into the page),
//! - always terminate the backend when the desktop app exits.
//!
//! No shell plugin, unrestricted filesystem access or remote content is used.

use std::io::ErrorKind;
use std::net::TcpListener;
use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use tauri::Manager;
use tauri::RunEvent;

struct BackendChild(Mutex<Option<Child>>);

fn free_loopback_port() -> Option<u16> {
    let listener = TcpListener::bind(("127.0.0.1", 0)).ok()?;
    listener.local_addr().ok().map(|addr| addr.port())
}

fn candidate_binaries() -> Vec<PathBuf> {
    let mut candidates = Vec::new();
    if let Some(explicit) = std::env::var_os("REELFORGE_BIN") {
        candidates.push(PathBuf::from(explicit));
    }
    if let Some(path) = std::env::var_os("PATH") {
        for dir in std::env::split_paths(&path) {
            candidates.push(dir.join("reelforge"));
        }
    }
    // Development convenience: walk up from the current directory looking for
    // the project virtual environment. Release builds should set REELFORGE_BIN.
    if let Ok(mut cwd) = std::env::current_dir() {
        for _ in 0..6 {
            candidates.push(cwd.join(".venv/bin/reelforge"));
            if !cwd.pop() {
                break;
            }
        }
    }
    candidates
}

fn find_reelforge_binary() -> Option<PathBuf> {
    candidate_binaries()
        .into_iter()
        .find(|candidate| candidate.is_file())
}

fn wait_until_ready(port: u16, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        match TcpStream::connect(("127.0.0.1", port)) {
            Ok(_) => return true,
            Err(err)
                if matches!(
                    err.kind(),
                    ErrorKind::ConnectionRefused | ErrorKind::TimedOut
                ) =>
            {
                thread::sleep(Duration::from_millis(200));
            }
            Err(_) => thread::sleep(Duration::from_millis(200)),
        }
    }
    false
}

fn main() {
    let backend = BackendChild(Mutex::new(None));

    let app = tauri::Builder::default()
        .manage(backend)
        .setup(|app| {
            let port = free_loopback_port().ok_or("no free loopback port available")?;
            let binary = find_reelforge_binary()
                .ok_or("reelforge executable not found; set REELFORGE_BIN")?;
            let child = {
                let mut command = Command::new(binary);
                command
                    .args(["studio", "--no-open", "--host", "127.0.0.1"])
                    .args(["--port", &port.to_string()])
                    .stdin(Stdio::null())
                    .stdout(Stdio::null())
                    .stderr(Stdio::null());
                // Ensure the backend dies with the desktop process, even on SIGKILL.
                #[cfg(unix)]
                unsafe {
                    use std::os::unix::process::CommandExt;
                    command.pre_exec(|| {
                        if libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGTERM) == -1 {
                            return Err(std::io::Error::last_os_error());
                        }
                        Ok(())
                    });
                }
                command.spawn()?
            };
            app.state::<BackendChild>()
                .0
                .lock()
                .expect("backend lock")
                .replace(child);

            let window = app
                .get_webview_window("main")
                .ok_or("main window missing from configuration")?;
            thread::spawn(move || {
                if wait_until_ready(port, Duration::from_secs(60)) {
                    let url = format!("http://127.0.0.1:{port}/");
                    if let Ok(parsed) = url.parse() {
                        let _ = window.navigate(parsed);
                    }
                } else {
                    eprintln!("ReelForge backend did not become ready on port {port}");
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building ReelForge Studio");

    app.run(|app, event| {
        if matches!(event, RunEvent::Exit) {
            if let Some(mut child) = app
                .state::<BackendChild>()
                .0
                .lock()
                .expect("backend lock")
                .take()
            {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    });
}

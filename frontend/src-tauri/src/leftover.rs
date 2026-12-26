//! Clears away a backend that outlived its app.
//!
//! Up to 1.6.0 a normal Quit (⌘Q, the menu, the Dock) left the backend
//! running, and a crash or a force quit still can. It keeps the port, so the
//! next launch would talk to it instead of its own backend: after an update,
//! that is the new window on the old version's code. The shell therefore
//! stops such a leftover before it starts its own.

use std::net::TcpStream;
use std::process::Command;
use std::thread;
use std::time::{Duration, Instant};

/// How long a leftover gets to shut down by itself before it is killed.
const STOP_TIMEOUT: Duration = Duration::from_secs(5);

/// Stop a leftover backend on `port`. Anything else that uses the port, the
/// backend of a SportsDash that is still open included, is left alone.
pub fn stop(port: u16) {
    if !is_listening(port) {
        return;
    }
    let leftovers: Vec<String> = listening_pids(port)
        .into_iter()
        .filter(|pid| is_leftover(&describe(pid)))
        .collect();
    if leftovers.is_empty() {
        return;
    }
    signal("-TERM", &leftovers);
    let deadline = Instant::now() + STOP_TIMEOUT;
    while is_listening(port) {
        if Instant::now() >= deadline {
            signal("-KILL", &leftovers);
            thread::sleep(Duration::from_millis(250));
            return;
        }
        thread::sleep(Duration::from_millis(50));
    }
}

fn is_listening(port: u16) -> bool {
    TcpStream::connect(("127.0.0.1", port)).is_ok()
}

fn listening_pids(port: u16) -> Vec<String> {
    let port = format!("-tiTCP:{port}");
    output("/usr/sbin/lsof", &["-nP", &port, "-sTCP:LISTEN"])
        .split_whitespace()
        .map(str::to_owned)
        .collect()
}

/// The parent's process id and the executable's path, as `ps` prints them.
fn describe(pid: &str) -> String {
    output("/bin/ps", &["-ww", "-o", "ppid=,comm=", "-p", pid])
}

/// Whether a line from [`describe`] is a SportsDash backend whose app is
/// gone. macOS hands a process to launchd (process 1) when its parent ends;
/// while the app is open, the parent is the app.
fn is_leftover(line: &str) -> bool {
    let Some((parent, executable)) = line.trim().split_once(char::is_whitespace) else {
        return false;
    };
    parent == "1"
        && executable
            .trim()
            .ends_with("/sportsdash-backend/sportsdash-backend")
}

fn signal(name: &str, pids: &[String]) {
    let _ = Command::new("/bin/kill").arg(name).args(pids).status();
}

fn output(program: &str, args: &[&str]) -> String {
    Command::new(program)
        .args(args)
        .output()
        .map(|out| String::from_utf8_lossy(&out.stdout).into_owned())
        .unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::is_leftover;

    const BACKEND: &str =
        "/Applications/SportsDash.app/Contents/Resources/sportsdash-backend/sportsdash-backend";

    #[test]
    fn a_backend_without_its_app_is_a_leftover() {
        assert!(is_leftover(&format!("    1 {BACKEND}\n")));
        assert!(is_leftover(
            "1 /Volumes/My Disk/SportsDash.app/Contents/Resources/sportsdash-backend/sportsdash-backend"
        ));
    }

    #[test]
    fn the_backend_of_an_open_app_is_not() {
        assert!(!is_leftover(&format!(" 8126 {BACKEND}\n")));
        assert!(!is_leftover(&format!("   11 {BACKEND}\n")));
    }

    #[test]
    fn another_program_on_the_port_is_not() {
        assert!(!is_leftover("    1 /usr/local/bin/python3.12\n"));
        assert!(!is_leftover("    1 /opt/tools/sportsdash-backend\n"));
        assert!(!is_leftover(""));
    }
}

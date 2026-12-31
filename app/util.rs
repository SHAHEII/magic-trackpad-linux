// SPDX-License-Identifier: GPL-3.0-or-later
//! Subprocess helper and small text helpers.

use std::io::{ErrorKind, Read};
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

#[derive(Clone, Debug)]
pub struct CmdResult {
    pub code: i32,
    pub stdout: String,
    pub stderr: String,
}

impl CmdResult {
    pub fn new(code: i32, stdout: &str, stderr: &str) -> Self {
        Self { code, stdout: stdout.into(), stderr: stderr.into() }
    }

    pub fn ok(&self) -> bool {
        self.code == 0
    }

    /// stderr, or stdout, or "".
    pub fn message(&self) -> String {
        let text = if self.stderr.is_empty() { &self.stdout } else { &self.stderr };
        text.trim().to_string()
    }

    pub fn detail(&self) -> String {
        let text = self.message();
        if text.is_empty() { format!("exit {}", self.code) } else { text }
    }
}

/// Runs a command. Tests pass a fake so nothing touches the real desktop.
pub type Runner<'a> = &'a dyn Fn(&[String]) -> CmdResult;

pub fn argv(parts: &[&str]) -> Vec<String> {
    parts.iter().map(|part| part.to_string()).collect()
}

pub fn run_cmd(argv: &[String]) -> CmdResult {
    run_cmd_for(argv, Duration::from_secs(8))
}

pub fn run_cmd_for(argv: &[String], timeout: Duration) -> CmdResult {
    let spawned = Command::new(&argv[0])
        .args(&argv[1..])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn();
    let mut child = match spawned {
        Ok(child) => child,
        Err(error) if error.kind() == ErrorKind::NotFound => {
            return CmdResult::new(127, "", &format!("{} not found", argv[0]));
        }
        Err(error) => return CmdResult::new(126, "", &format!("{}: {error}", argv[0])),
    };
    let stdout = drain(child.stdout.take());
    let stderr = drain(child.stderr.take());
    let deadline = Instant::now() + timeout;
    let code = loop {
        match child.try_wait() {
            Ok(Some(status)) => break status.code().unwrap_or(-1),
            Ok(None) if Instant::now() < deadline => thread::sleep(Duration::from_millis(2)),
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                break 124;
            }
        }
    };
    // A grandchild can hold the pipe open after a kill, so do not wait forever.
    let read = |pipe: mpsc::Receiver<String>| {
        pipe.recv_timeout(Duration::from_secs(1)).unwrap_or_default()
    };
    let (stdout, mut stderr) = (read(stdout), read(stderr));
    if code == 124 && stderr.is_empty() {
        stderr = "timed out".into();
    }
    CmdResult { code, stdout, stderr }
}

fn drain(pipe: Option<impl Read + Send + 'static>) -> mpsc::Receiver<String> {
    let (send, receive) = mpsc::channel();
    thread::spawn(move || {
        let mut bytes = Vec::new();
        if let Some(mut pipe) = pipe {
            let _ = pipe.read_to_end(&mut bytes);
        }
        let _ = send.send(String::from_utf8_lossy(&bytes).into_owned());
    });
    receive
}

/// Finds a program on PATH.
pub fn which(name: &str) -> Option<std::path::PathBuf> {
    use std::os::unix::fs::PermissionsExt;
    std::env::split_paths(&std::env::var_os("PATH")?).map(|dir| dir.join(name)).find(|path| {
        path.metadata().is_ok_and(|meta| meta.is_file() && meta.permissions().mode() & 0o111 != 0)
    })
}

#[derive(Clone, Debug, PartialEq)]
pub enum BusValue {
    Text(String),
    Flag(bool),
    List(Vec<String>),
    Int(i64),
    Float(f64),
    Other,
}

fn busctl_strings(text: &str) -> Vec<String> {
    let mut found = Vec::new();
    let mut bytes = text.bytes().peekable();
    while let Some(byte) = bytes.next() {
        if byte != b'"' {
            continue;
        }
        let mut value = Vec::new();
        let mut closed = false;
        while let Some(byte) = bytes.next() {
            match byte {
                b'"' => {
                    closed = true;
                    break;
                }
                b'\\' => match bytes.next() {
                    Some(b'n') => value.push(b'\n'),
                    Some(b't') => value.push(b'\t'),
                    Some(b'r') => value.push(b'\r'),
                    Some(b'x') => {
                        let digits: Vec<u8> = bytes.by_ref().take(2).collect();
                        let digits = String::from_utf8_lossy(&digits).into_owned();
                        value.extend(u8::from_str_radix(&digits, 16));
                    }
                    Some(first @ b'0'..=b'7') => {
                        let mut number = u32::from(first - b'0');
                        for _ in 0..2 {
                            match bytes.peek() {
                                Some(digit @ b'0'..=b'7') => {
                                    number = number * 8 + u32::from(digit - b'0');
                                    bytes.next();
                                }
                                _ => break,
                            }
                        }
                        value.push(number as u8);
                    }
                    Some(other) => value.push(other),
                    None => {}
                },
                other => value.push(other),
            }
        }
        if closed {
            found.push(String::from_utf8_lossy(&value).into_owned());
        }
    }
    found
}

pub fn parse_busctl_value(text: &str) -> Option<BusValue> {
    let body = text.trim();
    let mut words = body.split_whitespace();
    let kind = words.next()?;
    Some(match kind {
        "s" => BusValue::Text(busctl_strings(body).into_iter().next().unwrap_or_default()),
        "as" => BusValue::List(busctl_strings(body)),
        "b" => BusValue::Flag(words.next()? == "true"),
        "u" | "i" | "n" | "q" | "y" | "t" | "x" => BusValue::Int(words.next()?.parse().ok()?),
        "d" => BusValue::Float(words.next()?.parse().ok()?),
        _ => BusValue::Other,
    })
}

/// File contents, or "" when it cannot be read.
pub fn read_text(path: &Path) -> String {
    std::fs::read(path)
        .map(|bytes| String::from_utf8_lossy(&bytes).into_owned())
        .unwrap_or_default()
}

pub fn write_text(path: &Path, text: &str) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    std::fs::write(path, text)
}

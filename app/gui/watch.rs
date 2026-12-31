// SPDX-License-Identifier: GPL-3.0-or-later
//! Kernel hotplug events, and the socket that keeps a single copy running.

use std::io::{ErrorKind, Read, Write};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::PathBuf;
use std::time::Duration;

use rustix::net::netlink::{KOBJECT_UEVENT, SocketAddrNetlink};
use rustix::net::{AddressFamily, RecvFlags, SocketFlags, SocketType, bind, recv, socket_with};

use super::{Controller, post};
use crate::ids::APP_ID;
use crate::uevent::uevent_relevant;

/// Pokes the app when a device that could be a trackpad comes or goes.
pub fn watch_kernel() {
    let open = || -> rustix::io::Result<_> {
        let kind = SocketType::RAW;
        let socket =
            socket_with(AddressFamily::NETLINK, kind, SocketFlags::CLOEXEC, Some(KOBJECT_UEVENT))?;
        bind(&socket, &SocketAddrNetlink::new(0, 1))?;
        Ok(socket)
    };
    // Without it the regular poll still notices changes.
    let Ok(socket) = open() else { return };
    std::thread::spawn(move || {
        let mut buffer = vec![0_u8; 65536];
        loop {
            match recv(&socket, &mut buffer[..], RecvFlags::empty()) {
                Ok((size, _)) if uevent_relevant(&buffer[..size]) => {
                    post(Controller::device_activity);
                }
                // NOBUFS means events were lost, so look at the devices again.
                Err(rustix::io::Errno::NOBUFS) => post(Controller::device_activity),
                Ok(_) | Err(rustix::io::Errno::INTR) => {}
                Err(_) => return,
            }
        }
    });
}

fn socket_path() -> PathBuf {
    let directory = std::env::var_os("XDG_RUNTIME_DIR").filter(|value| !value.is_empty());
    match directory {
        Some(directory) => PathBuf::from(directory).join(format!("{APP_ID}.sock")),
        None => {
            let user = rustix::process::getuid().as_raw();
            std::env::temp_dir().join(format!("{APP_ID}-{user}.sock"))
        }
    }
}

/// Asks a running copy to show its window.
fn wake_other(path: &PathBuf) -> bool {
    let Ok(mut other) = UnixStream::connect(path) else { return false };
    let _ = other.set_write_timeout(Some(Duration::from_millis(500)));
    other.write_all(b"show\n").is_ok()
}

/// False when another copy is running. It has been asked to show its window.
pub fn claim_instance() -> bool {
    let path = socket_path();
    let listener = match UnixListener::bind(&path) {
        Ok(listener) => listener,
        Err(error) if error.kind() == ErrorKind::AddrInUse => {
            if wake_other(&path) {
                return false;
            }
            // Left behind by a copy that did not exit cleanly.
            let _ = std::fs::remove_file(&path);
            match UnixListener::bind(&path) {
                Ok(listener) => listener,
                Err(_) => return true,
            }
        }
        Err(_) => return true,
    };
    std::thread::spawn(move || {
        for client in listener.incoming().flatten() {
            let mut request = [0_u8; 8];
            let _ = client.set_read_timeout(Some(Duration::from_millis(500)));
            if (&client).read(&mut request).is_ok_and(|size| request[..size].starts_with(b"show")) {
                post(Controller::show_window);
            }
        }
    });
    true
}

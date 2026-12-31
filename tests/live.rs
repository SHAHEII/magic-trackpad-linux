// SPDX-License-Identifier: GPL-3.0-or-later
//! Talks to the real Bluetooth service. Run it by hand on a PC with an adapter:
//! cargo test --test live -- --ignored --nocapture

use std::sync::mpsc;
use std::time::Duration;

use magic_trackpad::bluez::{Command, Event, spawn};
use magic_trackpad::util::{argv, run_cmd};

#[test]
#[ignore = "needs a Bluetooth adapter, and scans for three seconds"]
fn lists_and_scans() {
    let (send, receive) = mpsc::channel();
    let commands = spawn(move |event| drop(send.send(event)));
    let next = |wanted: fn(&Event) -> bool| loop {
        let event = receive.recv_timeout(Duration::from_secs(10)).expect("Bluetooth answers");
        if let Event::Log(text) = &event {
            println!("log: {text}");
        }
        if wanted(&event) {
            return event;
        }
    };
    let list = |full| commands.unbounded_send(Command::List { full }).unwrap();

    list(true);
    let Event::Listed { listing, .. } = next(|event| matches!(event, Event::Listed { .. })) else {
        unreachable!()
    };
    assert_eq!(listing.error, "");
    println!("{} adapters, {} devices", listing.adapters.len(), listing.devices.len());
    let adapter = listing.adapters.first().expect("an adapter").clone();

    commands.unbounded_send(Command::StartScan).unwrap();
    assert!(matches!(next(|event| matches!(event, Event::Scanning(_))), Event::Scanning(true)));
    std::thread::sleep(Duration::from_secs(3));
    let state = || {
        let query =
            ["busctl", "get-property", "org.bluez", &adapter, "org.bluez.Adapter1", "Discovering"];
        run_cmd(&argv(&query)).stdout.trim().to_string()
    };
    assert_eq!(state(), "b true", "discovery is still running");
    commands.unbounded_send(Command::StopScan).unwrap();
    next(|event| matches!(event, Event::Scanning(false)));
    std::thread::sleep(Duration::from_millis(500));
    println!("after stopping: {}", state());
}

// SPDX-License-Identifier: GPL-3.0-or-later
//! BlueZ over D-Bus: device list, discovery, and pairing.
//!
//! One thread owns one system bus connection for as long as the app runs. That
//! matters twice: BlueZ ends a discovery when the client that started it
//! disconnects, and it only calls a pairing agent on the connection that
//! registered it. Magic Trackpads are BR/EDR, so the discovery filter is
//! Transport=bredr. Legacy mode registers a KeyboardOnly agent and answers
//! PIN 0000, which is what Magic Trackpad 1 asks for.

use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use futures_channel::mpsc::{UnboundedReceiver, UnboundedSender, unbounded};
use futures_util::stream::{FuturesUnordered, StreamExt};
use futures_util::{FutureExt, select};
use serde::de::DeserializeOwned;
use zbus::{Connection, MatchRule, MessageStream, ObjectPath, OwnedObjectPath, OwnedVariant};

use crate::ids::AGENT_PATH;
use crate::inventory::BlueZView;

const SERVICE: &str = "org.bluez";
const ADAPTER: &str = "org.bluez.Adapter1";
const DEVICE: &str = "org.bluez.Device1";
const BATTERY: &str = "org.bluez.Battery1";
const MANAGER: &str = "org.bluez.AgentManager1";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";

type Properties = HashMap<String, OwnedVariant>;
type Objects = HashMap<OwnedObjectPath, HashMap<String, Properties>>;

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Listing {
    pub adapters: Vec<String>,
    pub devices: Vec<BlueZView>,
    /// Why BlueZ could not be read, or "".
    pub error: String,
}

#[derive(Debug)]
pub enum Command {
    /// `full` is echoed back: a full refresh also re-reads the kernel devices.
    List {
        full: bool,
    },
    StartScan,
    StopScan,
    Pair {
        device: BlueZView,
        mode: String,
    },
}

#[derive(Debug)]
pub enum Event {
    Listed {
        listing: Listing,
        full: bool,
    },
    Scanning(bool),
    Log(String),
    Paired {
        ok: bool,
        message: String,
    },
    /// A device or battery property changed.
    Activity,
}

pub type Commands = UnboundedSender<Command>;
type Emit = Arc<dyn Fn(Event) + Send + Sync>;

/// Starts the Bluetooth thread. `emit` is called on that thread.
pub fn spawn(emit: impl Fn(Event) + Send + Sync + 'static) -> Commands {
    let (send, receive) = unbounded();
    let emit: Emit = Arc::new(emit);
    std::thread::Builder::new()
        .name("bluez".into())
        .spawn(move || zbus::block_on(serve(receive, emit)))
        .expect("can start a thread");
    send
}

pub fn parse_modalias(value: &str) -> Option<(u32, u32)> {
    let ids = regex_lite::Regex::new(r"v([0-9A-Fa-f]{4})p([0-9A-Fa-f]{4})").expect("valid regex");
    let fields = ids.captures(value)?;
    let hex = |index: usize| u32::from_str_radix(&fields[index], 16).ok();
    Some((hex(1)?, hex(2)?))
}

pub fn capability_for(mode: &str) -> &'static str {
    match mode {
        "legacy" => "KeyboardOnly",
        "justworks" => "NoInputNoOutput",
        _ => "KeyboardDisplay",
    }
}

pub fn pair_hint(output: &str) -> &'static str {
    let lowered = output.to_lowercase();
    if lowered.contains("authentication") || lowered.contains("pin") {
        " Put the trackpad in pairing mode and try Legacy PIN 0000."
    } else if lowered.contains("host is down")
        || lowered.contains("page timeout")
        || lowered.contains("page-timeout")
    {
        " The trackpad is asleep. Click it, then pair again."
    } else {
        ""
    }
}

/// Answers BlueZ, but only about the device the user is pairing right now.
#[derive(Clone)]
struct Agent {
    device: Arc<Mutex<Option<String>>>,
    emit: Emit,
}

impl Agent {
    fn check(&self, device: &ObjectPath<'_>, message: String) -> zbus::fdo::Result<()> {
        let expected = self.device.lock().map(|device| device.clone()).unwrap_or_default();
        if expected.as_deref() != Some(device.as_str()) {
            return Err(zbus::fdo::Error::AccessDenied("not pairing this device".into()));
        }
        (self.emit)(Event::Log(message));
        Ok(())
    }
}

#[zbus::interface(name = "org.bluez.Agent1")]
impl Agent {
    fn request_pin_code(&self, device: ObjectPath<'_>) -> zbus::fdo::Result<String> {
        self.check(&device, "Bluetooth asked for a PIN. Answering 0000.".into())?;
        Ok("0000".into())
    }

    fn request_passkey(&self, device: ObjectPath<'_>) -> zbus::fdo::Result<u32> {
        self.check(&device, "Bluetooth asked for a passkey. Answering 0.".into())?;
        Ok(0)
    }

    fn request_confirmation(&self, device: ObjectPath<'_>, passkey: u32) -> zbus::fdo::Result<()> {
        self.check(&device, format!("Confirming passkey {passkey:06}."))
    }

    fn request_authorization(&self, device: ObjectPath<'_>) -> zbus::fdo::Result<()> {
        self.check(&device, "Authorized the connection.".into())
    }

    fn authorize_service(&self, device: ObjectPath<'_>, uuid: &str) -> zbus::fdo::Result<()> {
        self.check(&device, format!("Authorized service {uuid}."))
    }

    fn display_pin_code(&self, device: ObjectPath<'_>, pincode: &str) -> zbus::fdo::Result<()> {
        self.check(&device, format!("Trackpad displayed PIN {pincode}."))
    }

    fn display_passkey(
        &self,
        device: ObjectPath<'_>,
        passkey: u32,
        _entered: u16,
    ) -> zbus::fdo::Result<()> {
        self.check(&device, format!("Type passkey {passkey:06} if you are asked for it."))
    }

    fn cancel(&self) {
        (self.emit)(Event::Log("Bluetooth cancelled the pairing prompt.".into()));
    }

    fn release(&self) {}
}

/// The text of a D-Bus error, without the wrapping zbus adds.
fn describe(error: &zbus::Error) -> String {
    match error {
        zbus::Error::MethodError(name, detail, _) => {
            detail.clone().unwrap_or_else(|| name.to_string())
        }
        other => other.to_string(),
    }
}

async fn call<B>(
    bus: &Connection,
    path: &str,
    interface: &str,
    method: &str,
    body: &B,
) -> Result<zbus::Message, String>
where
    B: serde::Serialize + zbus::DynamicType,
{
    let reply = bus.call_method(Some(SERVICE), path, Some(interface), method, body).await;
    reply.map_err(|error| describe(&error))
}

async fn set_true(bus: &Connection, path: &str, interface: &str, name: &str) -> Result<(), String> {
    let body = (interface, name, zbus::Variant::from(true));
    call(bus, path, PROPERTIES, "Set", &body).await.map(drop)
}

fn property<T: DeserializeOwned + TryFrom<OwnedVariant>>(
    properties: Option<&Properties>,
    name: &str,
) -> Option<T> {
    T::try_from(properties?.get(name)?.try_clone().ok()?).ok()
}

fn view(path: &OwnedObjectPath, interfaces: &HashMap<String, Properties>) -> BlueZView {
    let device = interfaces.get(DEVICE);
    let text = |name| property::<String>(device, name).unwrap_or_default();
    let flag = |name| property::<bool>(device, name).unwrap_or_default();
    let (vendor, product) = parse_modalias(&text("Modalias")).unwrap_or_default();
    let battery = property::<u8>(interfaces.get(BATTERY), "Percentage").map(i64::from);
    BlueZView {
        path: path.to_string(),
        address: text("Address"),
        name: text("Name"),
        paired: flag("Paired"),
        connected: flag("Connected"),
        trusted: flag("Trusted"),
        vendor,
        product,
        battery: battery.filter(|level| *level <= 100),
    }
}

async fn list(bus: &Connection) -> Listing {
    let reply =
        call(bus, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", &()).await;
    let objects = reply.and_then(|message| {
        message.body().deserialize::<Objects>().map_err(|error| error.to_string())
    });
    let objects = match objects {
        Ok(objects) => objects,
        Err(error) => {
            let error = format!("BlueZ is not available ({error}).");
            return Listing { error, ..Listing::default() };
        }
    };
    let mut listing = Listing::default();
    for (path, interfaces) in &objects {
        if interfaces.contains_key(ADAPTER) {
            listing.adapters.push(path.to_string());
        } else if interfaces.contains_key(DEVICE) {
            listing.devices.push(view(path, interfaces));
        }
    }
    listing.adapters.sort();
    listing.devices.sort_by(|first, second| first.path.cmp(&second.path));
    listing
}

/// Returns whether discovery is running afterwards.
async fn start_scan(bus: &Connection, emit: &Emit) -> bool {
    let log = |text: String| emit(Event::Log(text));
    let listing = list(bus).await;
    let Some(adapter) = listing.adapters.first() else {
        log(if listing.error.is_empty() {
            "No Bluetooth adapter found.".into()
        } else {
            listing.error
        });
        return false;
    };
    if let Err(error) = set_true(bus, adapter, ADAPTER, "Powered").await {
        log(format!("Could not power the adapter: {error}"));
        return false;
    }
    let filter = HashMap::from([("Transport", zbus::Variant::from("bredr"))]);
    if call(bus, adapter, ADAPTER, "SetDiscoveryFilter", &(filter,)).await.is_err() {
        log("Discovery filter was rejected; scanning every transport.".into());
    }
    match call(bus, adapter, ADAPTER, "StartDiscovery", &()).await {
        Err(error) if !error.contains("in progress") && !error.contains("InProgress") => {
            log(format!("Could not start scanning: {error}"));
            false
        }
        _ => {
            log("Scanning for Bluetooth devices. Hold the trackpad button until the light blinks."
                .into());
            true
        }
    }
}

async fn stop_scan(bus: &Connection) {
    for adapter in list(bus).await.adapters {
        let _ = call(bus, &adapter, ADAPTER, "StopDiscovery", &()).await;
    }
}

async fn register_agent(bus: &Connection, agent: &Agent, mode: &str) -> Result<(), String> {
    let path = ObjectPath::try_from(AGENT_PATH).map_err(|error| error.to_string())?;
    // `at` leaves an agent from an earlier attempt in place.
    let served = bus.object_server().at(AGENT_PATH, agent.clone()).await;
    served.map_err(|error| describe(&error))?;
    let _ = call(bus, "/org/bluez", MANAGER, "UnregisterAgent", &(&path,)).await;
    let capability = capability_for(mode);
    call(bus, "/org/bluez", MANAGER, "RegisterAgent", &(&path, capability)).await?;
    call(bus, "/org/bluez", MANAGER, "RequestDefaultAgent", &(&path,)).await?;
    (agent.emit)(Event::Log(format!("Pairing agent registered ({capability}).")));
    Ok(())
}

async fn pair(
    bus: &Connection,
    agent: &Agent,
    device: &BlueZView,
    mode: &str,
) -> Result<(), String> {
    let log = |text: String| (agent.emit)(Event::Log(text));
    if !device.might_be_pad() {
        log("This device does not look like a Magic Trackpad. Pairing it anyway because you \
             selected it."
            .into());
    }
    register_agent(bus, agent, mode).await?;
    let _ = set_true(bus, &device.path, DEVICE, "Trusted").await;
    let title = device.title();
    let step = async |method: &'static str| {
        let result = call(bus, &device.path, DEVICE, method, &()).await;
        result.map_err(|error| format!("{method} failed: {error}.{}", pair_hint(&error)))
    };
    if device.paired {
        log(format!("{title} is already paired. Connecting."));
    } else {
        log(format!("Pairing {title}. If it asks for a PIN, the answer is 0000."));
        step("Pair").await?;
        log("Pair succeeded. Connecting.".into());
    }
    step("Connect").await.map(drop)
}

async fn pair_once(bus: &Connection, agent: &Agent, device: BlueZView, mode: String) {
    let claimed = agent.device.lock().is_ok_and(|mut current| {
        let free = current.is_none();
        if free {
            *current = Some(device.path.clone());
        }
        free
    });
    if !claimed {
        let message = "A pairing attempt is already running.".into();
        return (agent.emit)(Event::Paired { ok: false, message });
    }
    let result = pair(bus, agent, &device, &mode).await;
    // Do not stay the system's default agent once the user's pairing is over.
    if let Ok(path) = ObjectPath::try_from(AGENT_PATH) {
        let _ = call(bus, "/org/bluez", MANAGER, "UnregisterAgent", &(&path,)).await;
    }
    if let Ok(mut current) = agent.device.lock() {
        *current = None;
    }
    let ok = result.is_ok();
    let message = result.err().unwrap_or_else(|| format!("{} is connected.", device.title()));
    (agent.emit)(Event::Paired { ok, message });
}

async fn run(bus: &Connection, agent: &Agent, command: Command) {
    let emit = &agent.emit;
    match command {
        Command::List { full } => emit(Event::Listed { listing: list(bus).await, full }),
        Command::StartScan => emit(Event::Scanning(start_scan(bus, emit).await)),
        Command::StopScan => {
            stop_scan(bus).await;
            emit(Event::Scanning(false));
        }
        Command::Pair { device, mode } => pair_once(bus, agent, device, mode).await,
    }
}

async fn property_changes(bus: &Connection) -> zbus::Result<MessageStream> {
    let rule = MatchRule::builder()
        .msg_type(zbus::message::Type::Signal)
        .sender(SERVICE)
        .interface(PROPERTIES)
        .member("PropertiesChanged")
        .build()?;
    MessageStream::for_match_rule(rule, bus, None).await
}

/// Answers every command with the reason there is no system bus.
async fn without_bus(mut commands: UnboundedReceiver<Command>, emit: Emit, reason: String) {
    let error = format!("System D-Bus is not available ({reason}).");
    while let Some(command) = commands.next().await {
        match command {
            Command::List { full } => {
                let listing = Listing { error: error.clone(), ..Listing::default() };
                emit(Event::Listed { listing, full });
            }
            Command::StartScan | Command::StopScan => {
                emit(Event::Log(error.clone()));
                emit(Event::Scanning(false));
            }
            Command::Pair { .. } => emit(Event::Paired { ok: false, message: error.clone() }),
        }
    }
}

async fn serve(mut commands: UnboundedReceiver<Command>, emit: Emit) {
    // Pairing waits for the user, so this is longer than the usual 25 seconds.
    let built = zbus::connection::Builder::system().method_timeout(Duration::from_secs(60));
    let bus = match built.build().await {
        Ok(bus) => bus,
        Err(error) => return without_bus(commands, emit, describe(&error)).await,
    };
    let agent = Agent { device: Arc::default(), emit: emit.clone() };
    let mut changes = property_changes(&bus).await.ok().map(|stream| stream.fuse());
    let mut jobs = FuturesUnordered::new();
    loop {
        let changed = async {
            match &mut changes {
                Some(stream) => stream.next().await,
                None => std::future::pending().await,
            }
        };
        // Commands run side by side, so the list keeps updating during pairing.
        select! {
            command = commands.next() => match command {
                Some(command) => jobs.push(run(&bus, &agent, command)),
                None => return,
            },
            _ = jobs.select_next_some() => {}
            message = changed.fuse() => match message {
                Some(Ok(message)) => {
                    let body = message.body();
                    let changed = body.deserialize::<(String, Properties, Vec<String>)>();
                    if changed.is_ok_and(|(name, ..)| name == DEVICE || name == BATTERY) {
                        emit(Event::Activity);
                    }
                }
                Some(Err(_)) => {}
                None => changes = None,
            },
        }
    }
}

# SPDX-License-Identifier: GPL-3.0-or-later
"""BlueZ pairing agent and wizard operations.

The agent is a Qt D-Bus object on the system bus. Pair and Connect run via
QProcess so the Qt loop can answer RequestPinCode while bluetoothd waits.
Discovery itself uses busctl. Magic Trackpads are BR/EDR, so the discovery
filter is Transport=bredr. Legacy mode registers a KeyboardOnly agent and
answers PIN 0000, which is what Magic Trackpad 1 asks for.
"""

from __future__ import annotations

from PySide6.QtCore import ClassInfo, QObject, QProcess, Signal, Slot
from PySide6.QtDBus import (
    QDBusAbstractAdaptor,
    QDBusConnection,
    QDBusInterface,
    QDBusMessage,
    QDBusObjectPath,
)

from magic_trackpad.bluez_util import (
    address_from_path,
    capability_for,
    discovery_filter_argv,
    parse_bluez_tree,
    parse_modalias,
)
from magic_trackpad.ids import AGENT_PATH, is_magic_trackpad
from magic_trackpad.inventory import BlueZView
from magic_trackpad.util import parse_busctl_value, run_cmd


@ClassInfo(**{"D-Bus Interface": "org.bluez.Agent1"})
class AgentAdaptor(QDBusAbstractAdaptor):
    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)

    @Slot(QDBusObjectPath, result=str)
    def RequestPinCode(self, device) -> str:
        self.parent().agent_event("pin", str(device.path() if hasattr(device, "path") else device))
        return "0000"

    @Slot()
    def Release(self) -> None:
        self.parent().agent_event("release", "")

    @Slot()
    def Cancel(self) -> None:
        self.parent().agent_event("cancel", "")

    @Slot(QDBusObjectPath)
    def RequestAuthorization(self, device) -> None:
        self.parent().agent_event("authorize", str(device))

    @Slot(QDBusObjectPath, str)
    def AuthorizeService(self, device, uuid: str) -> None:
        self.parent().agent_event("service", uuid)

    @Slot(QDBusObjectPath, "uint")
    def RequestConfirmation(self, device, passkey: int) -> None:
        self.parent().agent_event("confirm", str(passkey))

    @Slot(QDBusObjectPath, result="uint")
    def RequestPasskey(self, device) -> int:
        self.parent().agent_event("passkey", "")
        return 0

    @Slot(QDBusObjectPath, str)
    def DisplayPinCode(self, device, pincode: str) -> None:
        self.parent().agent_event("display-pin", pincode)

    @Slot(QDBusObjectPath, "uint", "ushort")
    def DisplayPasskey(self, device, passkey: int, entered: int) -> None:
        self.parent().agent_event("display-passkey", f"{passkey} entered={entered}")


class AgentService(QObject):
    message = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.adaptor = AgentAdaptor(self)
        self._exported = False

    def agent_event(self, kind: str, detail: str) -> None:
        if kind == "pin":
            self.message.emit(f"Bluetooth asked for a PIN for {detail}. Answering 0000.")
        elif kind == "confirm":
            self.message.emit(f"Confirming passkey {detail}.")
        elif kind == "passkey":
            self.message.emit("Bluetooth asked for a passkey. Answering 0.")
        elif kind == "display-pin":
            self.message.emit(f"Trackpad displayed PIN {detail}.")
        elif kind == "cancel":
            self.message.emit("Bluetooth cancelled the pairing prompt.")
        elif kind == "service":
            self.message.emit(f"Authorized service {detail}.")
        elif kind == "authorize":
            self.message.emit("Authorized the connection.")

    def export(self) -> tuple[bool, str]:
        if self._exported:
            return True, ""
        bus = QDBusConnection.systemBus()
        if not bus.isConnected():
            return False, "System D-Bus is not available."
        if not bus.registerObject(AGENT_PATH, self, QDBusConnection.RegisterOption.ExportAdaptors):
            return False, bus.lastError().message() or "Could not export the pairing agent."
        self._exported = True
        return True, ""


class BlueZController(QObject):
    log = Signal(str)
    devices_changed = Signal(object)
    finished = Signal(bool, str)

    def __init__(self) -> None:
        super().__init__()
        self.agent = AgentService()
        self.agent.message.connect(self.log)
        self.mode = "automatic"
        self._proc: QProcess | None = None
        self._after = None
        self._busy = False

    def set_mode(self, mode: str) -> None:
        self.mode = mode if mode in {"automatic", "legacy", "justworks"} else "automatic"

    def adapters_and_devices(self) -> tuple[list[str], list[BlueZView], str]:
        tree = run_cmd(["busctl", "tree", "org.bluez", "--list"], timeout=5)
        if tree.code == 127:
            return [], [], "busctl is not installed."
        if not tree.ok:
            detail = (tree.stderr or tree.stdout).strip() or f"exit {tree.code}"
            return [], [], f"BlueZ is not available ({detail})."
        adapters, paths = parse_bluez_tree(tree.stdout)
        devices: list[BlueZView] = []
        for path in paths:
            devices.append(self._read_device(path))
        return adapters, devices, ""

    def _property(self, path: str, interface: str, name: str):
        result = run_cmd(["busctl", "get-property", "org.bluez", path, interface, name], timeout=4)
        if not result.ok:
            return None
        return parse_busctl_value(result.stdout)

    def _read_device(self, path: str) -> BlueZView:
        name = self._property(path, "org.bluez.Device1", "Name") or ""
        paired = bool(self._property(path, "org.bluez.Device1", "Paired"))
        connected = bool(self._property(path, "org.bluez.Device1", "Connected"))
        trusted = bool(self._property(path, "org.bluez.Device1", "Trusted"))
        modalias = self._property(path, "org.bluez.Device1", "Modalias") or ""
        parsed = parse_modalias(str(modalias))
        vendor, product = parsed if parsed else (0, 0)
        battery = self._property(path, "org.bluez.Battery1", "Percentage")
        battery_value = battery if isinstance(battery, int) and 0 <= battery <= 100 else None
        return BlueZView(
            path=path,
            address=address_from_path(path),
            name=str(name),
            paired=paired,
            connected=connected,
            trusted=trusted,
            vendor=vendor,
            product=product,
            battery=battery_value,
        )

    def power_on(self, adapter: str) -> tuple[bool, str]:
        result = run_cmd(
            [
                "busctl",
                "set-property",
                "org.bluez",
                adapter,
                "org.bluez.Adapter1",
                "Powered",
                "b",
                "true",
            ],
            timeout=8,
        )
        if result.ok:
            return True, f"Powered on {adapter}."
        return False, (result.stderr or result.stdout).strip() or "Could not power on the adapter."

    def start_discovery(self, adapter: str) -> tuple[bool, str]:
        filtered = run_cmd(discovery_filter_argv(adapter), timeout=8)
        if not filtered.ok:
            self.log.emit("Discovery filter was rejected; scanning every transport.")
        result = run_cmd(
            ["busctl", "call", "org.bluez", adapter, "org.bluez.Adapter1", "StartDiscovery"],
            timeout=8,
        )
        if result.ok or "InProgress" in (result.stderr + result.stdout):
            return (
                True,
                "Scanning for Bluetooth devices. Hold the trackpad button until the light blinks.",
            )
        return False, (result.stderr or result.stdout).strip() or "StartDiscovery failed."

    def stop_discovery(self, adapter: str) -> None:
        run_cmd(
            ["busctl", "call", "org.bluez", adapter, "org.bluez.Adapter1", "StopDiscovery"],
            timeout=5,
        )

    def _ensure_agent(self) -> tuple[bool, str]:
        # RegisterAgent must be sent on the same connection that exports the
        # agent. A busctl subprocess would register itself, then exit, and
        # BlueZ would never reach our PIN handler.
        ok, detail = self.agent.export()
        if not ok:
            return False, detail
        bus = QDBusConnection.systemBus()
        manager = QDBusInterface("org.bluez", "/org/bluez", "org.bluez.AgentManager1", bus)
        manager.setTimeout(8000)
        path = QDBusObjectPath(AGENT_PATH)
        manager.call("UnregisterAgent", path)
        capability = capability_for(self.mode)
        registered = manager.call("RegisterAgent", path, capability)
        if registered.type() == QDBusMessage.MessageType.ErrorMessage:
            return False, registered.errorMessage() or "RegisterAgent failed."
        default = manager.call("RequestDefaultAgent", path)
        if default.type() == QDBusMessage.MessageType.ErrorMessage:
            return False, default.errorMessage() or "RequestDefaultAgent failed."
        self.log.emit(f"Pairing agent registered ({capability}).")
        return True, ""

    def pair_and_connect(self, device: BlueZView) -> None:
        if self._busy:
            self.finished.emit(False, "A pairing attempt is already running.")
            return
        if (
            not is_magic_trackpad(device.vendor, device.product, device.name)
            and "trackpad" not in device.name.lower()
        ):
            self.log.emit(
                "This device does not look like a Magic Trackpad. Pairing it anyway because you selected it."
            )
        ok, detail = self._ensure_agent()
        if not ok:
            self.finished.emit(False, detail)
            return
        run_cmd(
            [
                "busctl",
                "set-property",
                "org.bluez",
                device.path,
                "org.bluez.Device1",
                "Trusted",
                "b",
                "true",
            ],
            timeout=8,
        )
        if device.paired:
            self.log.emit(f"{device.name or device.address} is already paired. Connecting.")
            self._start_call(device, "Connect", None)
            return
        self.log.emit(
            f"Pairing {device.name or device.address}. If it asks for a PIN, the answer is 0000."
        )
        self._start_call(device, "Pair", "Connect")

    def _start_call(self, device: BlueZView, method: str, follow: str | None) -> None:
        self._busy = True
        self._after = (device, follow) if follow else None
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.finished.connect(
            lambda code, _status, method=method, device=device: self._call_finished(
                code, method, device
            )
        )
        self._proc = proc
        proc.start(
            "busctl",
            ["call", "org.bluez", device.path, "org.bluez.Device1", method],
        )
        if not proc.waitForStarted(3000):
            self._busy = False
            self.finished.emit(False, "Could not start busctl.")

    def _call_finished(self, code: int, method: str, device: BlueZView) -> None:
        output = ""
        if self._proc is not None:
            output = bytes(self._proc.readAllStandardOutput()).decode(errors="replace").strip()
        if code != 0:
            self._busy = False
            hint = _pair_hint(output)
            self.finished.emit(False, f"{method} failed: {output or f'exit {code}'}.{hint}")
            return
        follow = self._after
        self._after = None
        if follow and follow[1]:
            self.log.emit(f"{method} succeeded. Connecting.")
            self._busy = False
            self._start_call(follow[0], follow[1], None)
            return
        self._busy = False
        self.finished.emit(True, f"{device.name or device.address} is connected.")


def _pair_hint(output: str) -> str:
    lowered = output.lower()
    if "authentication" in lowered or "pin" in lowered:
        return " Put the trackpad in pairing mode and try Legacy PIN 0000."
    if "host is down" in lowered or "page timeout" in lowered:
        return " The trackpad is asleep. Click it, then pair again."
    return ""

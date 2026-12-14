# SPDX-License-Identifier: GPL-3.0-or-later
"""Main window. Opening a page does not query X; Apply is what talks to xinput."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from magic_trackpad.apply import apply_touchpad
from magic_trackpad.autostart import autostart_enabled, disable_autostart, enable_autostart
from magic_trackpad.backends.result import format_apply_report
from magic_trackpad.battery import scan_batteries
from magic_trackpad.bluez import BlueZController
from magic_trackpad.detect import scan_devices
from magic_trackpad.diagnostics import build_report
from magic_trackpad.fixes import FIX_EXPLANATIONS
from magic_trackpad.gui.icons import app_icon
from magic_trackpad.gui.tray import TrackpadTray
from magic_trackpad.gui.watch import HotplugWatcher
from magic_trackpad.ids import APP_NAME, is_magic_trackpad
from magic_trackpad.inventory import BlueZView, build_inventory, primary_device, status_line
from magic_trackpad.model import KernelSettings, TouchpadSettings
from magic_trackpad.notify import LowBatteryNotifier
from magic_trackpad.paths import SystemPaths
from magic_trackpad.root_helper import status as root_status
from magic_trackpad.session import desktop_and_display, x11_queries_allowed
from magic_trackpad.store import SettingsStore
from magic_trackpad.util import run_cmd


def _label(text: str, role: str = "") -> QLabel:
    widget = QLabel(text)
    widget.setWordWrap(True)
    if role:
        widget.setObjectName(role)
    return widget


def _card(title: str, body: QWidget) -> QFrame:
    frame = QFrame()
    frame.setObjectName("Card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 12, 14, 12)
    heading = _label(title, "Section")
    layout.addWidget(heading)
    layout.addWidget(body)
    return frame


class MainWindow(QMainWindow):
    def __init__(
        self,
        store: SettingsStore | None = None,
        scanner=None,
        apply_fn=None,
        quit_after_start: bool = False,
    ) -> None:
        super().__init__()
        self.store = store or SettingsStore()
        self._scanner = scanner or scan_devices
        self._apply_fn = apply_fn
        self._quit_after_start = quit_after_start
        self.last_apply_ok: bool | None = None
        self.devices = []
        self._bluez_devices: list[BlueZView] = []
        self._adapter = ""
        self._known_connected: set[str] = set()
        self._notifier = LowBatteryNotifier()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(960, 680)
        self.setMinimumSize(820, 560)

        self.tray = TrackpadTray(self)
        self.tray.open_action.triggered.connect(self._open_from_tray)
        self.tray.apply_action.triggered.connect(lambda: self.apply_settings(interactive=True))
        self.tray.quit_action.triggered.connect(self._quit)
        self.tray.icon.activated.connect(self._tray_activated)

        shell = QWidget()
        self.setCentralWidget(shell)
        row = QHBoxLayout(shell)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._build_sidebar())
        self.stack = QStackedWidget()
        row.addWidget(self.stack, 1)
        self._build_pages()

        self.bluez = BlueZController()
        self.bluez.log.connect(self._bt_log)
        self.bluez.finished.connect(self._bt_finished)
        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(1500)
        self._scan_timer.timeout.connect(self._refresh_discovery)

        self.watcher = HotplugWatcher(self)
        self.watcher.activity.connect(self._on_hotplug)
        QTimer.singleShot(0, self._startup)

    def _build_sidebar(self) -> QFrame:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(200)
        layout = QVBoxLayout(side)
        layout.setContentsMargins(12, 16, 12, 16)
        layout.addWidget(_label(APP_NAME, "Title"))
        layout.addWidget(_label("Apple trackpad setup", "Muted"))
        layout.addSpacing(12)
        self._nav_buttons = []
        for index, name in enumerate(
            ("Status", "Bluetooth", "Touchpad", "System fixes", "Diagnostics")
        ):
            button = QPushButton(name)
            button.setObjectName("Nav")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, i=index: self._show_page(i))
            layout.addWidget(button)
            self._nav_buttons.append(button)
        layout.addStretch(1)
        self.session_label = _label("", "Muted")
        layout.addWidget(self.session_label)
        return side

    def _build_pages(self) -> None:
        self.stack.addWidget(self._build_status())
        self.stack.addWidget(self._build_bluetooth())
        self.stack.addWidget(self._build_touchpad())
        self.stack.addWidget(self._build_fixes())
        self.stack.addWidget(self._build_diagnostics())
        self._show_page(0)

    def _show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for button_index, button in enumerate(self._nav_buttons):
            button.setChecked(button_index == index)

    def _page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        return page

    def _build_status(self) -> QWidget:
        page = self._page()
        layout = page.layout()
        layout.addWidget(_label("Status", "Title"))
        self.device_box = QVBoxLayout()
        holder = QWidget()
        holder.setLayout(self.device_box)
        layout.addWidget(holder)
        self.tray_hint = _label("", "Hint")
        layout.addWidget(self.tray_hint)
        prefs = QWidget()
        form = QVBoxLayout(prefs)
        form.setContentsMargins(0, 0, 0, 0)
        self.close_to_tray = QCheckBox("Close the window to the tray")
        self.start_login = QCheckBox("Start the tray at login")
        self.reapply = QCheckBox("Reapply settings when the trackpad connects")
        self.notify_low = QCheckBox("Notify when the battery is low")
        threshold_row = QHBoxLayout()
        threshold_row.addWidget(QLabel("Low-battery threshold"))
        self.threshold = QSpinBox()
        self.threshold.setRange(1, 50)
        self.threshold.setSuffix(" %")
        threshold_row.addWidget(self.threshold)
        threshold_row.addStretch(1)
        form.addWidget(self.close_to_tray)
        form.addWidget(self.start_login)
        form.addWidget(self.reapply)
        form.addWidget(self.notify_low)
        form.addLayout(threshold_row)
        layout.addWidget(_card("Preferences", prefs))
        self.status_note = _label("", "Hint")
        layout.addWidget(self.status_note)
        layout.addStretch(1)
        self._load_prefs()
        self.close_to_tray.toggled.connect(self._save_prefs)
        self.start_login.toggled.connect(self._toggle_login)
        self.reapply.toggled.connect(self._save_prefs)
        self.notify_low.toggled.connect(self._save_prefs)
        self.threshold.valueChanged.connect(self._save_prefs)
        return page

    def _build_bluetooth(self) -> QWidget:
        page = self._page()
        layout = page.layout()
        layout.addWidget(_label("Bluetooth", "Title"))
        layout.addWidget(
            _label(
                "Turn the trackpad on and hold the power button until the light blinks. "
                "Magic Trackpad 1 often needs PIN 0000. Trackpad 2 and USB-C usually pair "
                "with confirmation. A cable (Lightning or USB-C) does not need pairing.",
                "Hint",
            )
        )
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Pairing"))
        self.pair_mode = QComboBox()
        self.pair_mode.addItem("Automatic (PIN 0000 if asked)", "automatic")
        self.pair_mode.addItem("Legacy PIN 0000", "legacy")
        self.pair_mode.addItem("Just Works, no PIN", "justworks")
        saved_mode = self.pair_mode.findData(self.store.settings.pairing_mode)
        if saved_mode >= 0:
            self.pair_mode.setCurrentIndex(saved_mode)
        mode_row.addWidget(self.pair_mode, 1)
        layout.addLayout(mode_row)
        buttons = QHBoxLayout()
        self.scan_button = QPushButton("Scan")
        self.scan_button.setObjectName("Primary")
        self.pair_button = QPushButton("Pair and connect")
        self.scan_button.clicked.connect(self._toggle_scan)
        self.pair_button.clicked.connect(self._pair_selected)
        buttons.addWidget(self.scan_button)
        buttons.addWidget(self.pair_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.bt_list = QListWidget()
        layout.addWidget(self.bt_list, 1)
        self.bt_log = QPlainTextEdit()
        self.bt_log.setReadOnly(True)
        self.bt_log.setMaximumHeight(140)
        layout.addWidget(self.bt_log)
        return page

    def _build_touchpad(self) -> QWidget:
        page = self._page()
        layout = page.layout()
        layout.addWidget(_label("Touchpad", "Title"))
        self.backend_hint = _label("", "Hint")
        layout.addWidget(self.backend_hint)
        self.tap = QCheckBox("Tap to click")
        self.natural = QCheckBox("Natural scrolling")
        self.two_finger = QCheckBox("Two-finger scrolling (otherwise edge scrolling)")
        self.drag = QCheckBox("Tap and drag")
        self.drag_lock = QCheckBox("Tap drag lock")
        self.typing = QCheckBox("Disable while typing")
        for box in (
            self.tap,
            self.natural,
            self.two_finger,
            self.drag,
            self.drag_lock,
            self.typing,
        ):
            layout.addWidget(box)
        click_row = QHBoxLayout()
        click_row.addWidget(QLabel("Click"))
        self.click_finger = QRadioButton("Clickfinger")
        self.click_areas = QRadioButton("Button areas")
        self._click_group = QButtonGroup(self)
        self._click_group.addButton(self.click_finger)
        self._click_group.addButton(self.click_areas)
        click_row.addWidget(self.click_finger)
        click_row.addWidget(self.click_areas)
        click_row.addStretch(1)
        layout.addLayout(click_row)
        profile_row = QHBoxLayout()
        profile_row.addWidget(QLabel("Acceleration"))
        self.profile = QComboBox()
        self.profile.addItem("Adaptive", "adaptive")
        self.profile.addItem("Flat", "flat")
        profile_row.addWidget(self.profile)
        profile_row.addStretch(1)
        layout.addLayout(profile_row)
        speed_row = QHBoxLayout()
        speed_row.addWidget(QLabel("Pointer speed"))
        self.speed = QSlider(Qt.Orientation.Horizontal)
        self.speed.setRange(-100, 100)
        self.speed_value = QLabel("0.00")
        self.speed.valueChanged.connect(
            lambda value: self.speed_value.setText(f"{value / 100:.2f}")
        )
        speed_row.addWidget(self.speed, 1)
        speed_row.addWidget(self.speed_value)
        layout.addLayout(speed_row)
        scroll_row = QHBoxLayout()
        scroll_row.addWidget(QLabel("Scroll speed"))
        self.scroll = QDoubleSpinBox()
        self.scroll.setRange(0.1, 5.0)
        self.scroll.setSingleStep(0.1)
        self.scroll.setDecimals(2)
        scroll_row.addWidget(self.scroll)
        scroll_row.addWidget(
            _label(
                "libinput scroll factor. Kernel scroll_speed is on System fixes and only affects Trackpad 1.",
                "Hint",
            ),
            1,
        )
        layout.addLayout(scroll_row)
        self.banner = _label("", "Hint")
        layout.addWidget(self.banner)
        apply_row = QHBoxLayout()
        self.apply_button = QPushButton("Apply")
        self.apply_button.setObjectName("Primary")
        self.apply_button.clicked.connect(lambda: self.apply_settings(interactive=True))
        defaults = QPushButton("Recommended defaults")
        defaults.clicked.connect(self._load_touch_defaults)
        apply_row.addWidget(self.apply_button)
        apply_row.addWidget(defaults)
        apply_row.addStretch(1)
        layout.addLayout(apply_row)
        layout.addStretch(1)
        self._load_touch_form()
        return page

    def _build_fixes(self) -> QWidget:
        page = self._page()
        layout = page.layout()
        layout.addWidget(_label("System fixes", "Title"))
        layout.addWidget(
            _label(
                "These changes need an administrator password (pkexec). Each one can be undone. "
                "Nothing here is applied until you click Install.",
                "Hint",
            )
        )
        kernel = QWidget()
        kernel_layout = QVBoxLayout(kernel)
        kernel_layout.setContentsMargins(0, 0, 0, 0)
        kernel_layout.addWidget(_label(FIX_EXPLANATIONS["modprobe"], "Hint"))
        row = QHBoxLayout()
        row.addWidget(QLabel("scroll_speed"))
        self.k_speed = QSpinBox()
        self.k_speed.setRange(0, 63)
        row.addWidget(self.k_speed)
        self.k_accel = QCheckBox("scroll_acceleration")
        self.k_third = QCheckBox("emulate_3button")
        self.k_wheel = QCheckBox("emulate_scroll_wheel")
        row.addWidget(self.k_accel)
        row.addWidget(self.k_third)
        row.addWidget(self.k_wheel)
        kernel_layout.addLayout(row)
        layout.addWidget(_card("Kernel driver", kernel))
        for key, title in (
            ("quirks", "libinput quirks"),
            ("udev", "udev rules"),
            ("bluetooth", "Bluetooth input.conf"),
        ):
            body = _label(FIX_EXPLANATIONS[key], "Hint")
            layout.addWidget(_card(title, body))
        self.restart_bt = QCheckBox(
            "Restart Bluetooth after the input.conf fix (disconnects other devices briefly)"
        )
        layout.addWidget(self.restart_bt)
        buttons = QHBoxLayout()
        install = QPushButton("Install recommended fixes")
        install.setObjectName("Primary")
        undo = QPushButton("Undo all fixes")
        install.clicked.connect(lambda: self._run_fix("all", undo=False))
        undo.clicked.connect(self._confirm_undo)
        buttons.addWidget(install)
        buttons.addWidget(undo)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.fix_result = _label("", "Hint")
        layout.addWidget(self.fix_result)
        self.fix_state = _label("", "Muted")
        layout.addWidget(self.fix_state)
        layout.addStretch(1)
        self._load_kernel_form()
        return page

    def _build_diagnostics(self) -> QWidget:
        page = self._page()
        layout = page.layout()
        layout.addWidget(_label("Diagnostics", "Title"))
        layout.addWidget(
            _label(
                "Run checks when you want them. X11 properties are read only if this is an X11 session, and only after you click Run.",
                "Hint",
            )
        )
        row = QHBoxLayout()
        run = QPushButton("Run diagnostics")
        run.setObjectName("Primary")
        copy = QPushButton("Copy report")
        run.clicked.connect(self._run_diagnostics)
        copy.clicked.connect(self._copy_report)
        row.addWidget(run)
        row.addWidget(copy)
        row.addStretch(1)
        layout.addLayout(row)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setPlaceholderText("The report appears here.")
        layout.addWidget(self.report, 1)
        return page

    def _startup(self) -> None:
        desktop, display = desktop_and_display()
        self.session_label.setText(f"{desktop}\n{display}")
        self.backend_hint.setText(self._backend_sentence(desktop, display))
        if not self.tray.available():
            self.tray_hint.setText(
                "No system tray was detected. KDE Plasma provides a StatusNotifier watcher. "
                "On Hyprland, use a bar that has a tray, such as waybar with modules-right including tray."
            )
        else:
            self.tray.show()
            self.tray_hint.setText(
                "The tray icon shows the battery fill, the exact percent, and USB or Bluetooth."
            )
        self.refresh()
        if self._quit_after_start:
            return
        if self.store.settings.reapply_on_connect and any(
            device.connected for device in self.devices
        ):
            self.apply_settings(interactive=False)

    def _backend_sentence(self, desktop: str, display: str) -> str:
        if desktop == "plasma" and display == "x11":
            return "Apply uses KDE Plasma (KWin and kcminputrc) and xinput, because this is Plasma on X11."
        if desktop == "plasma":
            return "Apply uses KDE Plasma: KWin InputDevice on the session bus, and kcminputrc."
        if desktop == "hyprland":
            return "Apply uses hyprctl eval of hl.device and writes a file that hyprland.lua requires. Hyprland 0.57 and newer."
        if desktop == "gnome":
            return "Apply uses GNOME gsettings. GNOME has no scroll-factor key."
        if display == "x11":
            return "Apply uses xinput libinput properties."
        return "No Plasma, Hyprland, or GNOME session was detected. Apply will say so instead of pretending it worked."

    def refresh(self) -> None:
        hid = self._scanner()
        batteries = scan_batteries()
        _adapters, bluez_devices, bluez_error = self.bluez.adapters_and_devices()
        self._bluez_devices = bluez_devices
        if _adapters:
            self._adapter = _adapters[0]
        self.devices = build_inventory(hid, bluez_devices, batteries)
        self._known_connected = {
            view.address or view.name for view in self.devices if view.connected
        }
        self._render_devices()
        self.tray.update(primary_device(self.devices), self.store.settings.low_battery_percent)
        self._maybe_notify()
        self._render_fix_state()
        if bluez_error and not hid:
            self.status_note.setText(bluez_error)

    def _render_devices(self) -> None:
        while self.device_box.count():
            item = self.device_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not self.devices:
            self.device_box.addWidget(_label("No Magic Trackpad is connected or paired.", "Hint"))
            return
        for view in self.devices:
            state = "Connected" if view.connected else "Paired, not connected"
            driver = f"Driver {view.driver}." if view.driver else "Driver not bound."
            battery = status_line(view)
            text = f"{view.label}\n{state} · {view.transport}\n{battery}\n{driver}"
            self.device_box.addWidget(_card(view.name or view.label, _label(text)))

    def _maybe_notify(self) -> None:
        view = primary_device(self.devices)
        percent = view.battery_percent if view else None
        connected = bool(view and view.connected)
        if self._notifier.update(
            percent,
            self.store.settings.low_battery_percent,
            connected,
            self.store.settings.notify_low_battery,
        ):
            self.tray.notify_low(percent or 0)

    def _on_hotplug(self) -> None:
        previous = set(self._known_connected)
        self.refresh()
        if not self.store.settings.reapply_on_connect or self._quit_after_start:
            return
        if self._known_connected - previous:
            self.apply_settings(interactive=False)

    def _load_prefs(self) -> None:
        settings = self.store.settings
        self.close_to_tray.setChecked(settings.close_to_tray)
        self.start_login.setChecked(settings.start_at_login or autostart_enabled())
        self.reapply.setChecked(settings.reapply_on_connect)
        self.notify_low.setChecked(settings.notify_low_battery)
        self.threshold.setValue(settings.low_battery_percent)

    def _save_prefs(self) -> None:
        settings = self.store.settings
        settings.close_to_tray = self.close_to_tray.isChecked()
        settings.start_at_login = self.start_login.isChecked()
        settings.reapply_on_connect = self.reapply.isChecked()
        settings.notify_low_battery = self.notify_low.isChecked()
        settings.low_battery_percent = self.threshold.value()
        self.store.save()

    def _toggle_login(self) -> None:
        self._save_prefs()
        if self.start_login.isChecked():
            enable_autostart()
        else:
            disable_autostart()

    def _load_touch_form(self) -> None:
        touch = self.store.settings.touchpad
        self.tap.setChecked(touch.tap_to_click)
        self.natural.setChecked(touch.natural_scroll)
        self.two_finger.setChecked(touch.two_finger_scroll)
        self.drag.setChecked(touch.tap_and_drag)
        self.drag_lock.setChecked(touch.tap_drag_lock)
        self.typing.setChecked(touch.disable_while_typing)
        self.click_finger.setChecked(touch.click_method != "areas")
        self.click_areas.setChecked(touch.click_method == "areas")
        self.profile.setCurrentIndex(0 if touch.accel_profile != "flat" else 1)
        self.speed.setValue(int(round(touch.pointer_speed * 100)))
        self.scroll.setValue(touch.scroll_factor)

    def _load_touch_defaults(self) -> None:
        self.store.settings.touchpad = TouchpadSettings()
        self._load_touch_form()

    def _read_touch(self) -> TouchpadSettings:
        return TouchpadSettings(
            tap_to_click=self.tap.isChecked(),
            natural_scroll=self.natural.isChecked(),
            two_finger_scroll=self.two_finger.isChecked(),
            click_method="areas" if self.click_areas.isChecked() else "clickfinger",
            tap_and_drag=self.drag.isChecked(),
            tap_drag_lock=self.drag_lock.isChecked(),
            disable_while_typing=self.typing.isChecked(),
            pointer_speed=self.speed.value() / 100,
            accel_profile=self.profile.currentData(),
            scroll_factor=self.scroll.value(),
        ).sanitized()

    def apply_settings(self, interactive: bool = True) -> None:
        self.store.settings.touchpad = self._read_touch()
        self.store.save()
        if self._apply_fn is not None:
            results = self._apply_fn(self.store.settings.touchpad)
        else:
            results = apply_touchpad(self.store.settings.touchpad, devices=self._scanner())
        ok, text = format_apply_report(True, results)
        self.last_apply_ok = ok
        if interactive:
            self.banner.setText(text)
            self.banner.setObjectName("BannerOk" if ok else "BannerBad")
            self.banner.style().unpolish(self.banner)
            self.banner.style().polish(self.banner)
        elif not ok:
            self.status_note.setText(text)
            if self.tray.available():
                from PySide6.QtWidgets import QSystemTrayIcon

                self.tray.icon.showMessage(
                    APP_NAME,
                    "Could not apply settings. Open the app for the reason.",
                    QSystemTrayIcon.MessageIcon.Warning,
                    6000,
                )

    def _load_kernel_form(self) -> None:
        kernel = self.store.settings.kernel
        self.k_speed.setValue(kernel.scroll_speed)
        self.k_accel.setChecked(kernel.scroll_acceleration)
        self.k_third.setChecked(kernel.emulate_3button)
        self.k_wheel.setChecked(kernel.emulate_scroll_wheel)

    def _read_kernel(self) -> KernelSettings:
        kernel = KernelSettings(
            scroll_speed=self.k_speed.value(),
            scroll_acceleration=self.k_accel.isChecked(),
            emulate_3button=self.k_third.isChecked(),
            emulate_scroll_wheel=self.k_wheel.isChecked(),
        ).sanitized()
        self.store.settings.kernel = kernel
        self.store.save()
        return kernel

    def _render_fix_state(self) -> None:
        try:
            current = root_status(SystemPaths())
        except OSError:
            return
        installed = [
            name for name in ("modprobe", "quirks", "udev", "bluetooth") if current.get(name)
        ]
        if installed:
            self.fix_state.setText("Installed: " + ", ".join(installed) + ".")
        else:
            self.fix_state.setText("No managed system fixes are installed.")

    def _run_fix(self, component: str, undo: bool) -> None:
        kernel = self._read_kernel()
        helper = Path("/usr/libexec/magic-trackpad/magic-trackpad-root")
        command = ["install" if not undo else "undo", component]
        if not undo:
            command.extend(
                [
                    "--scroll-speed",
                    str(kernel.scroll_speed),
                    "--scroll-acceleration",
                    "1" if kernel.scroll_acceleration else "0",
                    "--emulate-3button",
                    "1" if kernel.emulate_3button else "0",
                    "--emulate-scroll-wheel",
                    "1" if kernel.emulate_scroll_wheel else "0",
                ]
            )
            if self.restart_bt.isChecked():
                command.append("--restart-bluetooth")
        if helper.is_file():
            result = run_cmd(["pkexec", str(helper), *command], timeout=180)
        else:
            shown = " ".join(command)
            self.fix_result.setText(
                "The polkit helper is not installed yet, so this was not run as root.\n"
                f"After installing the package it is pkexec {helper} {shown}\n"
                f"From a checkout: sudo python3 -m magic_trackpad --root-helper {shown}"
            )
            self.fix_result.setObjectName("BannerBad")
            return
        detail = (result.stdout or result.stderr).strip()
        self.fix_result.setText(detail or f"pkexec exited {result.code}")
        self.fix_result.setObjectName("BannerOk" if result.ok else "BannerBad")
        self._render_fix_state()

    def _confirm_undo(self) -> None:
        answer = QMessageBox.question(
            self,
            APP_NAME,
            "Remove the managed modprobe file, libinput quirks, udev rules, and restore input.conf?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._run_fix("all", undo=True)

    def _toggle_scan(self) -> None:
        if self._scan_timer.isActive():
            self._scan_timer.stop()
            if self._adapter:
                self.bluez.stop_discovery(self._adapter)
            self.scan_button.setText("Scan")
            return
        _adapters, _devices, error = self.bluez.adapters_and_devices()
        if error:
            self._bt_log(error)
            return
        if not _adapters:
            self._bt_log("No Bluetooth adapter found.")
            return
        self._adapter = _adapters[0]
        ok, message = self.bluez.power_on(self._adapter)
        self._bt_log(message if ok else f"Could not power the adapter: {message}")
        if not ok:
            return
        ok, message = self.bluez.start_discovery(self._adapter)
        self._bt_log(message)
        if ok:
            self.scan_button.setText("Stop scan")
            self._scan_timer.start()
            self._refresh_discovery()

    def _refresh_discovery(self) -> None:
        _adapters, devices, error = self.bluez.adapters_and_devices()
        if error:
            return
        self._bluez_devices = devices
        self.bt_list.clear()
        for device in devices:
            badge = (
                "Magic Trackpad"
                if is_magic_trackpad(device.vendor, device.product, device.name)
                else "Other device"
            )
            state = "connected" if device.connected else "paired" if device.paired else "new"
            item = QListWidgetItem(
                f"{device.name or 'Unknown'}  {device.address}  {state}  {badge}"
            )
            item.setData(Qt.ItemDataRole.UserRole, device.path)
            self.bt_list.addItem(item)

    def _selected_bluez(self) -> BlueZView | None:
        item = self.bt_list.currentItem()
        if item is None:
            return None
        path = item.data(Qt.ItemDataRole.UserRole)
        for device in self._bluez_devices:
            if device.path == path:
                return device
        return None

    def _pair_selected(self) -> None:
        device = self._selected_bluez()
        if device is None:
            self._bt_log("Select a device first.")
            return
        mode = self.pair_mode.currentData()
        self.bluez.set_mode(mode)
        self.store.settings.pairing_mode = mode
        self.store.save()
        if (
            not is_magic_trackpad(device.vendor, device.product, device.name)
            and "trackpad" not in device.name.lower()
        ):
            answer = QMessageBox.question(
                self, APP_NAME, "This does not look like a Magic Trackpad. Pair it anyway?"
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.pair_button.setEnabled(False)
        self.bluez.pair_and_connect(device)

    def _bt_log(self, text: str) -> None:
        self.bt_log.appendPlainText(text)

    def _bt_finished(self, ok: bool, message: str) -> None:
        self.pair_button.setEnabled(True)
        self._bt_log(message if ok else f"Could not pair: {message}")
        self.refresh()

    def _run_diagnostics(self) -> None:
        include_x11 = x11_queries_allowed()
        self.report.setPlainText(build_report(include_x11=include_x11))

    def _copy_report(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self.report.toPlainText())

    def _open_from_tray(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def _tray_activated(self, reason) -> None:
        if reason == self.tray.icon.ActivationReason.Trigger:
            self._open_from_tray()

    def _quit(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.quit()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if (
            self.store.settings.close_to_tray
            and self.tray.available()
            and not self._quit_after_start
        ):
            event.ignore()
            self.hide()
            return
        event.accept()

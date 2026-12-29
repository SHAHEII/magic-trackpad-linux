# SPDX-License-Identifier: GPL-3.0-or-later
"""Main window. Opening a page does not query X; Apply is what talks to xinput."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QProcess, QSize, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QColorDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from magic_trackpad import __version__
from magic_trackpad.apply import apply_touchpad
from magic_trackpad.autostart import (
    autostart_enabled,
    disable_autostart,
    enable_autostart,
    launch_command,
)
from magic_trackpad.backends.result import format_apply_report
from magic_trackpad.battery import scan_batteries
from magic_trackpad.bluez import BlueZController
from magic_trackpad.detect import scan_devices
from magic_trackpad.diagnostics import collect_checks, render_report
from magic_trackpad.fixes import FIX_EXPLANATIONS, bluetooth_ready
from magic_trackpad.gui import theme
from magic_trackpad.gui.icons import app_icon, nav_icon
from magic_trackpad.gui.tray import TrackpadTray
from magic_trackpad.gui.watch import HotplugWatcher
from magic_trackpad.gui.widgets import (
    BatteryRing,
    Card,
    Pill,
    Segmented,
    Swatch,
    Switch,
    ValueSlider,
    label,
    set_role,
    setting_row,
)
from magic_trackpad.ids import APP_NAME, is_magic_trackpad
from magic_trackpad.inventory import (
    BlueZView,
    DeviceView,
    build_inventory,
    primary_device,
)
from magic_trackpad.model import (
    DEFAULT_ACCENT,
    KernelSettings,
    TouchpadSettings,
    normalize_accent,
)
from magic_trackpad.notify import LowBatteryNotifier
from magic_trackpad.paths import SystemPaths
from magic_trackpad.root_helper import status as root_status
from magic_trackpad.session import desktop_and_display, is_nixos, x11_queries_allowed
from magic_trackpad.store import SettingsStore
from magic_trackpad.util import read_text

PAGES = ("Status", "Bluetooth", "Touchpad", "System fixes", "Diagnostics", "Appearance")
DESKTOP_NAMES = {"plasma": "KDE Plasma", "hyprland": "Hyprland", "gnome": "GNOME"}
DISPLAY_NAMES = {"wayland": "Wayland", "x11": "X11"}
TRANSPORT_NAMES = {"usb": "USB", "bluetooth": "Bluetooth"}
ROOT_HELPER = Path("/usr/libexec/magic-trackpad/magic-trackpad-root")
CHECK_TONES = {
    "fail": ("Problem", "bad"),
    "warn": ("Check", "warn"),
    "pass": ("OK", "ok"),
    "info": ("Info", "plain"),
}
FIXES = (
    (
        "modprobe",
        "Kernel driver",
        "Turns off 3-button emulation, which makes clicks feel misplaced. Scroll options affect Magic Trackpad 1 only.",
    ),
    (
        "quirks",
        "libinput quirks",
        "Palm and pressure values for older libinput releases. Diagnostics tells you if yours already has them.",
    ),
    (
        "udev",
        "USB power rules",
        "Stops USB power saving from interrupting a gesture on the Lightning and USB-C models.",
    ),
    (
        "bluetooth",
        "Bluetooth input settings",
        "Lets the Apple kernel driver handle the trackpad over Bluetooth, and stops idle disconnects.",
    ),
)


def _button(text: str, slot, role: str = "") -> QPushButton:
    button = QPushButton(text)
    if role:
        button.setObjectName(role)
    button.clicked.connect(lambda _checked=False: slot())
    return button


def _row(*widgets: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(10)
    for widget in widgets:
        row.addWidget(widget)
    row.addStretch(1)
    return row


def _clear(layout) -> None:
    while layout.count():
        widget = layout.takeAt(0).widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()


def _device_card(view: DeviceView, threshold: int) -> Card:
    percent = view.battery_percent
    caption = "AA cells" if view.generation == "mt1" else "battery"
    if view.charging:
        caption = "charging"
    ring = BatteryRing()
    ring.set(percent, view.connected, percent is not None and percent <= threshold, caption)
    body = QWidget()
    row = QHBoxLayout(body)
    row.setContentsMargins(0, 4, 0, 4)
    row.setSpacing(22)
    row.addWidget(ring)
    text = QVBoxLayout()
    text.setSpacing(10)
    text.addStretch(1)
    text.addWidget(label(view.label, "DeviceName"))
    pills = [Pill("Connected", "ok") if view.connected else Pill("Paired, not connected")]
    if view.connected:
        pills.append(Pill(TRANSPORT_NAMES.get(view.transport, "Unknown connection")))
        if view.driver == "magicmouse":
            pills.append(Pill("Apple driver active"))
        else:
            pills.append(Pill("Apple driver not active", "warn"))
    text.addLayout(_row(*pills))
    text.addStretch(1)
    row.addLayout(text, 1)
    card = Card()
    card.add(body)
    return card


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
        self.report_text = ""
        self.devices: list[DeviceView] = []
        self._shown_devices: tuple | None = None
        self._bluez_devices: list[BlueZView] = []
        self._adapter = ""
        self._known_connected: set[str] = set()
        self._fix_proc: QProcess | None = None
        self._notifier = LowBatteryNotifier()
        self.setWindowTitle(APP_NAME)
        self.resize(1000, 720)
        self.setMinimumSize(820, 560)

        self.tray = TrackpadTray(self)
        self.tray.open_action.triggered.connect(self._open_from_tray)
        self.tray.apply_action.triggered.connect(lambda: self.apply_settings(interactive=True))
        self.tray.quit_action.triggered.connect(self._quit)
        self.tray.icon.activated.connect(self._tray_activated)

        shell = QWidget()
        shell.setObjectName("Page")
        self.setCentralWidget(shell)
        row = QHBoxLayout(shell)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._build_sidebar())
        self.stack = QStackedWidget()
        row.addWidget(self.stack, 1)
        for build in (
            self._build_status,
            self._build_bluetooth,
            self._build_touchpad,
            self._build_fixes,
            self._build_diagnostics,
            self._build_appearance,
        ):
            self.stack.addWidget(build())
        self._show_page(0)
        self._refresh_icons()
        shell.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        shell.setFocus()

        self.bluez = BlueZController()
        self.bluez.log.connect(self._bt_log)
        self.bluez.finished.connect(self._bt_finished)
        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(1500)
        self._scan_timer.timeout.connect(self._refresh_discovery)

        self.watcher = HotplugWatcher(self)
        self.watcher.activity.connect(self._on_hotplug)
        QTimer.singleShot(0, self._startup)

    # Layout

    def _build_sidebar(self) -> QFrame:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(212)
        layout = QVBoxLayout(side)
        layout.setContentsMargins(14, 20, 14, 18)
        layout.setSpacing(4)
        brand = QHBoxLayout()
        brand.setSpacing(10)
        self.logo = QLabel()
        name = QLabel(APP_NAME)
        name.setObjectName("Brand")
        brand.addWidget(self.logo)
        brand.addWidget(name, 1)
        layout.addLayout(brand)
        layout.addSpacing(18)
        self._nav_buttons: list[QPushButton] = []
        for index, title in enumerate(PAGES):
            button = QPushButton(f"  {title}")
            button.setObjectName("Nav")
            button.setAccessibleName(title)
            button.setCheckable(True)
            button.setIconSize(QSize(20, 20))
            button.clicked.connect(lambda _checked=False, i=index: self._show_page(i))
            layout.addWidget(button)
            self._nav_buttons.append(button)
        layout.addStretch(1)
        self.session_label = label("", "Hint")
        layout.addWidget(self.session_label)
        return side

    def _show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for button_index, button in enumerate(self._nav_buttons):
            button.setChecked(button_index == index)

    def _page(self, title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout, QVBoxLayout]:
        """Return the page, its scrolling body, and an outer layout for a fixed footer."""
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("Page")
        body = QVBoxLayout(content)
        body.setContentsMargins(32, 26, 32, 26)
        body.setSpacing(14)
        body.addWidget(label(title, "Title"))
        body.addWidget(label(subtitle, "Muted"))
        body.addSpacing(4)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        return page, body, outer

    def _build_status(self) -> QWidget:
        page, body, _outer = self._page(
            "Status", "Your trackpad, its battery, and how the app runs."
        )
        self.device_box = QVBoxLayout()
        self.device_box.setSpacing(12)
        body.addLayout(self.device_box)
        self.status_note = label("", "BannerBad")
        self.status_note.hide()
        body.addWidget(self.status_note)

        self.reapply = Switch()
        self.start_login = Switch()
        self.close_to_tray = Switch()
        card = Card("App")
        card.add(
            setting_row(
                "Reapply on connect",
                "Restore your touchpad settings when the trackpad connects.",
                self.reapply,
            )
        )
        card.add(
            setting_row("Start at login", "Run in the tray after you sign in.", self.start_login)
        )
        card.add(
            setting_row(
                "Close to tray", "Keep running when you close the window.", self.close_to_tray
            )
        )
        body.addWidget(card)

        self.notify_low = Switch()
        self.threshold = ValueSlider(1, 50, 1, "{:.0f}%")
        card = Card("Battery")
        card.add(setting_row("Low battery warning", "Show a notification once.", self.notify_low))
        card.add(setting_row("Warn below", "", self.threshold))
        body.addWidget(card)
        self.tray_hint = label("", "Hint")
        body.addWidget(self.tray_hint)
        body.addStretch(1)

        self._load_prefs()
        self.close_to_tray.toggled.connect(self._save_prefs)
        self.start_login.toggled.connect(self._toggle_login)
        self.reapply.toggled.connect(self._save_prefs)
        self.notify_low.toggled.connect(self._save_prefs)
        self.threshold.changed.connect(self._save_prefs)
        return page

    def _build_bluetooth(self) -> QWidget:
        page, body, _outer = self._page(
            "Bluetooth",
            "Turn the trackpad on and hold its power button until the light blinks, then scan. "
            "A trackpad on a cable does not need pairing.",
        )
        self.pair_mode = Segmented(
            [("Automatic", "automatic"), ("PIN 0000", "legacy"), ("No PIN", "justworks")]
        )
        self.pair_mode.set_data(self.store.settings.pairing_mode)
        card = Card()
        card.add(
            setting_row(
                "Pairing method",
                "Automatic suits most trackpads. Use PIN 0000 if Magic Trackpad 1 refuses to pair.",
                self.pair_mode,
            )
        )
        body.addWidget(card)
        self.scan_button = _button("Scan", self._toggle_scan, "Primary")
        self.pair_button = _button("Pair and connect", self._pair_selected)
        body.addLayout(_row(self.scan_button, self.pair_button))
        self.bt_list = QListWidget()
        self.bt_list.setAccessibleName("Bluetooth devices")
        self.bt_list.setMinimumHeight(180)
        body.addWidget(self.bt_list, 1)
        body.addWidget(label("Activity", "Section"))
        self.bt_log = QPlainTextEdit()
        self.bt_log.setAccessibleName("Bluetooth activity")
        self.bt_log.setReadOnly(True)
        self.bt_log.setFixedHeight(110)
        body.addWidget(self.bt_log)
        return page

    def _build_touchpad(self) -> QWidget:
        page, body, outer = self._page("Touchpad", "Changes take effect when you press Apply.")
        self.speed = ValueSlider(-1, 1, 0.01, "{:+.2f}")
        self.profile = Segmented([("Adaptive", "adaptive"), ("Flat", "flat")])
        card = Card("Pointer")
        card.add(setting_row("Speed", "", self.speed))
        card.add(
            setting_row(
                "Acceleration",
                "Adaptive speeds up with faster movement. Flat stays constant.",
                self.profile,
            )
        )
        body.addWidget(card)

        self.scroll = ValueSlider(0.1, 5.0, 0.05, "{:.2f}×")
        self.natural = Switch()
        self.two_finger = Switch()
        card = Card("Scrolling")
        card.add(setting_row("Speed", "", self.scroll))
        card.add(setting_row("Natural scrolling", "Content follows your fingers.", self.natural))
        card.add(
            setting_row(
                "Two-finger scrolling", "When off, scroll along the edge instead.", self.two_finger
            )
        )
        body.addWidget(card)

        self.tap = Switch()
        self.click = Segmented([("By fingers", "clickfinger"), ("By area", "areas")])
        self.drag = Switch()
        self.drag_lock = Switch()
        self.typing = Switch()
        card = Card("Clicking")
        card.add(setting_row("Tap to click", "", self.tap))
        card.add(
            setting_row(
                "Right click",
                "By fingers: press with two fingers. By area: press the bottom right corner.",
                self.click,
            )
        )
        card.add(setting_row("Tap and drag", "Tap, then hold and move to drag.", self.drag))
        card.add(
            setting_row("Drag lock", "Lift your finger briefly without dropping.", self.drag_lock)
        )
        card.add(setting_row("Ignore while typing", "Avoids accidental touches.", self.typing))
        body.addWidget(card)
        self.backend_hint = label("", "Hint")
        body.addWidget(self.backend_hint)
        body.addStretch(1)

        footer = QFrame()
        footer.setObjectName("Footer")
        row = QHBoxLayout(footer)
        row.setContentsMargins(32, 12, 32, 12)
        row.setSpacing(10)
        self.banner = label("", "Hint")
        self.apply_button = _button("Apply", self.apply_settings, "Primary")
        row.addWidget(self.banner, 1)
        row.addWidget(_button("Defaults", self._load_touch_defaults))
        row.addWidget(self.apply_button)
        outer.addWidget(footer)

        self._load_touch_form()
        for switch in (
            self.tap,
            self.natural,
            self.two_finger,
            self.drag,
            self.drag_lock,
            self.typing,
        ):
            switch.toggled.connect(self._touch_edited)
        for control in (self.speed, self.scroll, self.profile, self.click):
            control.changed.connect(self._touch_edited)
        return page

    def _build_fixes(self) -> QWidget:
        page, body, _outer = self._page(
            "System fixes",
            "Optional. Run Diagnostics first and install only what it recommends. "
            "Each fix asks for your administrator password and can be undone.",
        )
        self._nixos = is_nixos()
        if self._nixos:
            card = Card("NixOS")
            card.add(
                label(
                    "NixOS manages these files, so set them in your configuration instead:\n"
                    "programs.magic-trackpad.systemFixes.enable = true;"
                )
            )
            body.addWidget(card)
        self.fix_result = label("", "Hint")
        self.fix_result.hide()
        body.addWidget(self.fix_result)
        self.k_speed = ValueSlider(0, 63, 1, "{:.0f}")
        self.k_accel = Switch()
        self.k_third = Switch()
        self.k_wheel = Switch()
        self.restart_bt = Switch()
        self._fix_rows: dict[str, tuple[Pill, QPushButton]] = {}
        for key, title, summary in FIXES:
            body.addWidget(self._fix_card(key, title, summary))
        self.install_all = _button("Install all", lambda: self._run_fix("all", undo=False))
        self.undo_all = _button("Undo all", self._confirm_undo)
        body.addLayout(_row(self.install_all, self.undo_all))
        body.addStretch(1)
        self._load_kernel_form()
        return page

    def _fix_card(self, key: str, title: str, summary: str) -> Card:
        card = Card()
        top = QWidget()
        layout = QHBoxLayout(top)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        text = QVBoxLayout()
        text.setSpacing(4)
        pill = Pill("Not installed")
        heading = QLabel(title)
        heading.setObjectName("RowTitle")
        text.addLayout(_row(heading, pill))
        text.addWidget(label(summary, "Hint"))
        details = QWidget()
        inner = QVBoxLayout(details)
        inner.setContentsMargins(0, 4, 0, 0)
        inner.setSpacing(12)
        inner.addWidget(label(FIX_EXPLANATIONS[key], "Hint"))
        if key == "modprobe":
            for name, control in (
                ("Scroll speed (scroll_speed)", self.k_speed),
                ("Scroll acceleration (scroll_acceleration)", self.k_accel),
                ("3-button emulation (emulate_3button)", self.k_third),
                ("Scroll wheel emulation (emulate_scroll_wheel)", self.k_wheel),
            ):
                inner.addWidget(setting_row(name, "", control))
        if key == "bluetooth":
            inner.addWidget(
                setting_row(
                    "Restart Bluetooth after installing",
                    "Needed before it takes effect. Other devices disconnect briefly.",
                    self.restart_bt,
                )
            )
        details.hide()
        toggle = QPushButton("Show details")
        toggle.setObjectName("Link")
        toggle.setCheckable(True)
        toggle.setAccessibleName(f"Show details for {title}")

        def show_details(on: bool) -> None:
            details.setVisible(on)
            toggle.setText("Hide details" if on else "Show details")

        toggle.toggled.connect(show_details)
        text.addLayout(_row(toggle))
        action = _button("Install", lambda: self._toggle_fix(key))
        action.setAccessibleName(f"Install or undo {title}")
        layout.addLayout(text, 1)
        layout.addWidget(action, 0, Qt.AlignmentFlag.AlignTop)
        card.add(top)
        card.layout().addWidget(details)
        self._fix_rows[key] = (pill, action)
        return card

    def _build_diagnostics(self) -> QWidget:
        page, body, _outer = self._page(
            "Diagnostics", "Checks the driver, desktop, and Bluetooth setup. Nothing is changed."
        )
        self.copy_button = _button("Copy report", self._copy_report)
        self.copy_button.setEnabled(False)
        body.addLayout(
            _row(_button("Run diagnostics", self._run_diagnostics, "Primary"), self.copy_button)
        )
        self.check_box = QVBoxLayout()
        body.addLayout(self.check_box)
        body.addStretch(1)
        return page

    def _build_appearance(self) -> QWidget:
        page, body, _outer = self._page(
            "Appearance", "Pick any colour. The window, icons, and tray follow it."
        )
        swatches = QWidget()
        row = QHBoxLayout(swatches)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self._swatch_group = QButtonGroup(self)
        self.swatches: list[Swatch] = []
        for name, color in theme.PRESETS:
            swatch = Swatch(name, color)
            swatch.clicked.connect(lambda _checked=False, c=color: self.set_accent(c))
            self._swatch_group.addButton(swatch)
            self.swatches.append(swatch)
            row.addWidget(swatch)
        row.addStretch(1)
        card = Card("App colour")
        card.add(swatches)
        custom = QWidget()
        row = QHBoxLayout(custom)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.accent_edit = QLineEdit()
        self.accent_edit.setMaxLength(7)
        self.accent_edit.setFixedWidth(100)
        self.accent_edit.editingFinished.connect(self._accent_typed)
        row.addWidget(self.accent_edit)
        row.addWidget(_button("Choose…", self._pick_accent))
        card.add(setting_row("Custom colour", "Type a hex code or open the colour picker.", custom))
        self.accent_edit.setAccessibleName("Colour hex code")
        body.addWidget(card)
        body.addLayout(_row(_button("Reset to purple", lambda: self.set_accent(DEFAULT_ACCENT))))
        body.addStretch(1)
        body.addWidget(label(f"{APP_NAME} {__version__}", "Hint"))
        self._show_accent()
        return page

    # Appearance

    def _refresh_icons(self) -> None:
        icon = app_icon()
        self.setWindowIcon(icon)
        self.logo.setPixmap(icon.pixmap(30, 30))
        for button, title in zip(self._nav_buttons, PAGES, strict=True):
            button.setIcon(nav_icon(title))

    def _show_accent(self) -> None:
        color = self.store.settings.accent_color
        self.accent_edit.setText(color)
        self._swatch_group.setExclusive(False)
        for swatch in self.swatches:
            swatch.setChecked(swatch.color == color)
        self._swatch_group.setExclusive(True)

    def _preview_accent(self, color: str) -> None:
        theme.apply_theme(QApplication.instance(), color)
        self._refresh_icons()
        self._update_tray()
        for widget in self.findChildren(QWidget):
            widget.update()

    def set_accent(self, color: str) -> None:
        self.store.settings.accent_color = normalize_accent(color)
        self.store.save()
        self._preview_accent(self.store.settings.accent_color)
        self._show_accent()

    def _accent_typed(self) -> None:
        text = self.accent_edit.text().strip().lower()
        color = "#" + text.lstrip("#")
        if normalize_accent(color) == color:
            if color != self.store.settings.accent_color:
                self.set_accent(color)
        self._show_accent()

    def _pick_accent(self) -> None:
        before = self.store.settings.accent_color
        dialog = QColorDialog(QColor(before), self)
        dialog.setWindowTitle("App colour")
        dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog)
        dialog.currentColorChanged.connect(lambda color: self._preview_accent(color.name()))
        accepted = dialog.exec()
        self.set_accent(dialog.selectedColor().name() if accepted else before)

    def _startup(self) -> None:
        desktop, display = desktop_and_display()
        names = (DESKTOP_NAMES.get(desktop, "Unknown desktop"), DISPLAY_NAMES.get(display, ""))
        self.session_label.setText(" · ".join(name for name in names if name))
        self.backend_hint.setText(self._backend_sentence(desktop, display))
        if not self.tray.available():
            self.tray_hint.setText(
                "No system tray was found. On Hyprland, add a tray to your bar, "
                "such as the tray module in waybar."
            )
        else:
            self.tray.show()
            self.tray_hint.hide()
        self.refresh()
        if self._quit_after_start:
            return
        if self.store.settings.reapply_on_connect and any(
            device.connected for device in self.devices
        ):
            self.apply_settings(interactive=False)

    def _backend_sentence(self, desktop: str, display: str) -> str:
        if desktop == "plasma":
            return "Applied through KDE Plasma" + (" and xinput." if display == "x11" else ".")
        if desktop == "hyprland":
            return "Applied through Hyprland and saved for the next login. Needs Hyprland 0.57 or newer."
        if desktop == "gnome":
            return "Applied through GNOME settings. GNOME has no scroll speed option."
        if display == "x11":
            return "Applied through xinput."
        return "No supported desktop was detected, so settings can be saved but not applied."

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
        self._update_tray()
        self._fill_bluetooth_list()
        self._maybe_notify()
        self._render_fix_state()
        if bluez_error and not hid:
            self._note(bluez_error)

    def _note(self, text: str) -> None:
        self.status_note.setText(text)
        self.status_note.setVisible(bool(text))

    def _update_tray(self) -> None:
        self.tray.update(primary_device(self.devices), self.store.settings.low_battery_percent)

    def _render_devices(self) -> None:
        threshold = self.store.settings.low_battery_percent
        state = (threshold, *(repr(view) for view in self.devices))
        if state == self._shown_devices:
            return
        self._shown_devices = state
        _clear(self.device_box)
        if not self.devices:
            card = Card()
            card.add(label("No trackpad found", "DeviceName"))
            card.layout().addWidget(
                label("Plug it in with a cable, or pair it on the Bluetooth page.", "Muted")
            )
            self.device_box.addWidget(card)
        for view in self.devices:
            self.device_box.addWidget(_device_card(view, threshold))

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
        self.threshold.set_value(settings.low_battery_percent)

    def _save_prefs(self) -> None:
        settings = self.store.settings
        settings.close_to_tray = self.close_to_tray.isChecked()
        settings.start_at_login = self.start_login.isChecked()
        settings.reapply_on_connect = self.reapply.isChecked()
        settings.notify_low_battery = self.notify_low.isChecked()
        settings.low_battery_percent = int(self.threshold.value())
        self.store.save()
        self._render_devices()
        self._update_tray()

    def _toggle_login(self) -> None:
        self._save_prefs()
        if self.start_login.isChecked():
            enable_autostart()
        else:
            disable_autostart()

    def _load_touch_form(self, touch: TouchpadSettings | None = None) -> None:
        touch = touch or self.store.settings.touchpad
        self.tap.setChecked(touch.tap_to_click)
        self.natural.setChecked(touch.natural_scroll)
        self.two_finger.setChecked(touch.two_finger_scroll)
        self.drag.setChecked(touch.tap_and_drag)
        self.drag_lock.setChecked(touch.tap_drag_lock)
        self.typing.setChecked(touch.disable_while_typing)
        self.click.set_data(touch.click_method)
        self.profile.set_data(touch.accel_profile)
        self.speed.set_value(touch.pointer_speed)
        self.scroll.set_value(touch.scroll_factor)

    def _load_touch_defaults(self) -> None:
        self._load_touch_form(TouchpadSettings())

    def _touch_edited(self) -> None:
        changed = self._read_touch() != self.store.settings.touchpad
        self.banner.setToolTip("")
        self.banner.setText("Changes not applied yet." if changed else "")
        set_role(self.banner, "Hint")

    def _read_touch(self) -> TouchpadSettings:
        return TouchpadSettings(
            tap_to_click=self.tap.isChecked(),
            natural_scroll=self.natural.isChecked(),
            two_finger_scroll=self.two_finger.isChecked(),
            click_method=self.click.data(),
            tap_and_drag=self.drag.isChecked(),
            tap_drag_lock=self.drag_lock.isChecked(),
            disable_while_typing=self.typing.isChecked(),
            pointer_speed=self.speed.value(),
            accel_profile=self.profile.data(),
            scroll_factor=self.scroll.value(),
        ).sanitized()

    def apply_settings(self, interactive: bool = True) -> None:
        # A reconnect applies what was saved, not edits still open in the form.
        if interactive:
            self.store.settings.touchpad = self._read_touch()
            self.store.save()
        if self._apply_fn is not None:
            results = self._apply_fn(self.store.settings.touchpad)
        else:
            results = apply_touchpad(self.store.settings.touchpad, devices=self._scanner())
        ok, text = format_apply_report(True, results)
        self.last_apply_ok = ok
        if interactive:
            self.banner.setText("Applied." if ok else text)
            self.banner.setToolTip(text)
            set_role(self.banner, "BannerOk" if ok else "BannerBad")
            if ok:
                self._note("")
        elif not ok:
            self._note(text)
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
        self.k_speed.set_value(kernel.scroll_speed)
        self.k_accel.setChecked(kernel.scroll_acceleration)
        self.k_third.setChecked(kernel.emulate_3button)
        self.k_wheel.setChecked(kernel.emulate_scroll_wheel)

    def _read_kernel(self) -> KernelSettings:
        kernel = KernelSettings(
            scroll_speed=int(self.k_speed.value()),
            scroll_acceleration=self.k_accel.isChecked(),
            emulate_3button=self.k_third.isChecked(),
            emulate_scroll_wheel=self.k_wheel.isChecked(),
        ).sanitized()
        self.store.settings.kernel = kernel
        self.store.save()
        return kernel

    def _render_fix_state(self) -> None:
        busy = self._fix_proc is not None
        try:
            current = root_status(SystemPaths())
        except OSError:
            return
        if self._nixos:
            # The module writes input.conf without our marker.
            current["bluetooth"] = bluetooth_ready(read_text(SystemPaths().input_conf))
        for key, (pill, action) in self._fix_rows.items():
            installed = bool(current.get(key))
            pill.set("Installed" if installed else "Not installed", "ok" if installed else "plain")
            action.setText("Undo" if installed else "Install")
            action.setEnabled(not busy and not self._nixos)
        any_installed = any(current.get(key) for key in self._fix_rows)
        self.install_all.setEnabled(not busy and not self._nixos)
        self.undo_all.setEnabled(not busy and not self._nixos and any_installed)

    def _toggle_fix(self, key: str) -> None:
        self._run_fix(key, undo=self._fix_rows[key][1].text() == "Undo")

    def _show_fix_result(self, text: str, role: str) -> None:
        self.fix_result.setText(text)
        set_role(self.fix_result, role)
        self.fix_result.show()

    def _run_fix(self, component: str, undo: bool) -> None:
        if self._fix_proc is not None:
            return
        kernel = self._read_kernel()
        command = ["undo" if undo else "install", component]
        if not undo:
            command += [
                "--scroll-speed",
                str(kernel.scroll_speed),
                "--scroll-acceleration",
                str(int(kernel.scroll_acceleration)),
                "--emulate-3button",
                str(int(kernel.emulate_3button)),
                "--emulate-scroll-wheel",
                str(int(kernel.emulate_scroll_wheel)),
            ]
            if self.restart_bt.isChecked() and component in {"bluetooth", "all"}:
                command.append("--restart-bluetooth")
        if not ROOT_HELPER.is_file():
            launch = launch_command().removesuffix(" --tray")
            self._show_fix_result(
                "The administrator helper is not installed, so nothing was changed. "
                f"Run this in a terminal instead:\nsudo {launch} --root-helper {' '.join(command)}",
                "BannerBad",
            )
            return
        proc = QProcess(self)
        self._fix_proc = proc
        proc.finished.connect(lambda code, _status: self._fix_finished(code))
        proc.errorOccurred.connect(self._fix_error)
        self._show_fix_result("Waiting for your administrator password…", "Hint")
        self._render_fix_state()
        proc.start("pkexec", [str(ROOT_HELPER), *command])

    def _fix_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._fix_proc = None
            self._show_fix_result("pkexec could not be started. Is polkit installed?", "BannerBad")
            self._render_fix_state()

    def _fix_finished(self, code: int) -> None:
        proc, self._fix_proc = self._fix_proc, None
        if proc is None:
            return
        output = bytes(proc.readAllStandardOutput()).decode(errors="replace").strip()
        errors = bytes(proc.readAllStandardError()).decode(errors="replace").strip()
        proc.deleteLater()
        try:
            text = "\n".join(json.loads(output)["messages"])
        except (ValueError, KeyError, TypeError):
            text = output or errors
        if code == 126:
            text = "Cancelled. Nothing was changed."
        self._show_fix_result(text or f"pkexec exited {code}", "BannerBad" if code else "BannerOk")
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
        self._fill_bluetooth_list()

    def _fill_bluetooth_list(self) -> None:
        """Rebuild the list without losing the selection. Trackpads come first."""
        current = self.bt_list.currentItem()
        selected = current.data(Qt.ItemDataRole.UserRole) if current else None

        def is_pad(device: BlueZView) -> bool:
            return is_magic_trackpad(device.vendor, device.product, device.name)

        devices = sorted(self._bluez_devices, key=lambda device: not is_pad(device))
        if selected is None and devices and is_pad(devices[0]):
            selected = devices[0].path
        self.bt_list.clear()
        for device in devices:
            state = "Connected" if device.connected else "Paired" if device.paired else "New"
            item = QListWidgetItem(
                f"{device.name or 'Unknown device'}   {state}   {device.address}"
            )
            item.setData(Qt.ItemDataRole.UserRole, device.path)
            self.bt_list.addItem(item)
            if device.path == selected:
                self.bt_list.setCurrentItem(item)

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
        mode = self.pair_mode.data()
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
        checks = collect_checks(include_x11=x11_queries_allowed())
        self.report_text = render_report(checks)
        self.copy_button.setEnabled(True)
        _clear(self.check_box)
        card = Card()
        order = {"fail": 0, "warn": 1, "pass": 2, "info": 3}
        for check in sorted(checks, key=lambda check: order[check.status]):
            text, tone = CHECK_TONES[check.status]
            card.add(setting_row(check.name, check.detail, Pill(text, tone)))
        self.check_box.addWidget(card)

    def _copy_report(self) -> None:
        QApplication.clipboard().setText(self.report_text)

    def _open_from_tray(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def _tray_activated(self, reason) -> None:
        if reason == self.tray.icon.ActivationReason.Trigger:
            self._open_from_tray()

    def _quit(self) -> None:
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

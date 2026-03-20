from __future__ import annotations

import os
import threading
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from disk_audit import human_size, scan_disk
from package_audit import (
    audit_all,
    detect_managers,
    winget_install,
    winget_upgrade_all,
)
from service_ops import has_systemd, list_services, read_service_logs, run_service_action
from settings import load_settings, save_settings


class OpsCenterQtWindow(QtWidgets.QMainWindow):
    services_ready = QtCore.Signal(list)
    service_action_done = QtCore.Signal(bool, str)
    logs_ready = QtCore.Signal(str, str)
    disk_ready = QtCore.Signal(object, object, object)
    status_error = QtCore.Signal(str)
    package_ready = QtCore.Signal(list, list)
    package_action_done = QtCore.Signal(bool, str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Windows Ops Center")
        self.resize(1320, 880)

        self.settings = load_settings()
        self.theme_values = ["dark", "light"]
        self.service_state_values = ["all", "running", "failed", "inactive"]
        self.managers: list[str] = []
        self.include_unknown_updates = bool(self.settings.get("include_unknown_updates", True))

        self.services_ready.connect(self._render_services)
        self.service_action_done.connect(self._on_service_action_done)
        self.logs_ready.connect(self._on_logs_ready)
        self.disk_ready.connect(self._render_disk)
        self.status_error.connect(self._set_status)
        self.package_ready.connect(self._render_package_audit)
        self.package_action_done.connect(self._on_package_action_done)

        self._build_ui()
        self._apply_theme(self.settings.get("theme", "dark"))
        self.refresh_services()
        self.scan_disk()
        self.refresh_packages()

    def _build_ui(self):
        root = QtWidgets.QWidget()
        self.setCentralWidget(root)
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)

        title = QtWidgets.QLabel("Windows Ops Center")
        title.setStyleSheet("font-size: 30px; font-weight: 700;")
        outer.addWidget(title)

        subtitle = QtWidgets.QLabel("Service control, disk auditing, and package maintenance")
        outer.addWidget(subtitle)

        head = QtWidgets.QHBoxLayout()
        outer.addLayout(head)
        head.addWidget(QtWidgets.QLabel("Theme"))
        self.theme_box = QtWidgets.QComboBox()
        self.theme_box.addItems(self.theme_values)
        self.theme_box.setCurrentText(str(self.settings.get("theme", "dark")))
        self.theme_box.currentTextChanged.connect(self._on_theme_changed)
        head.addWidget(self.theme_box)
        head.addStretch(1)

        self.tabs = QtWidgets.QTabWidget()
        outer.addWidget(self.tabs, 1)
        self.tabs.addTab(self._build_services_tab(), "Services")
        self.tabs.addTab(self._build_disk_tab(), "Disk")
        self.tabs.addTab(self._build_packages_tab(), "Packages")

        self.status_label = QtWidgets.QLabel("Ready")
        outer.addWidget(self.status_label)

    def _build_services_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)

        controls = QtWidgets.QHBoxLayout()
        layout.addLayout(controls)
        controls.addWidget(QtWidgets.QLabel("Search"))
        self.service_search = QtWidgets.QLineEdit(str(self.settings.get("service_search", "")))
        self.service_search.returnPressed.connect(self.refresh_services)
        controls.addWidget(self.service_search, 1)
        controls.addWidget(QtWidgets.QLabel("State"))
        self.service_state = QtWidgets.QComboBox()
        self.service_state.addItems(self.service_state_values)
        state = str(self.settings.get("service_state_filter", "all"))
        self.service_state.setCurrentText(state if state in self.service_state_values else "all")
        self.service_state.currentTextChanged.connect(lambda _v: self.refresh_services())
        controls.addWidget(self.service_state)
        refresh_btn = QtWidgets.QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_services)
        controls.addWidget(refresh_btn)

        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        layout.addWidget(split, 1)

        top = QtWidgets.QWidget()
        top_layout = QtWidgets.QVBoxLayout(top)
        top_layout.addWidget(QtWidgets.QLabel("Services"))
        self.service_list = QtWidgets.QListWidget()
        self.service_list.itemSelectionChanged.connect(self._on_service_selected)
        top_layout.addWidget(self.service_list, 1)
        split.addWidget(top)

        actions = QtWidgets.QHBoxLayout()
        layout.addLayout(actions)
        for action in ("start", "stop", "restart", "enable", "disable"):
            btn = QtWidgets.QPushButton(action.title())
            btn.clicked.connect(lambda _=False, a=action: self._do_service_action(a))
            actions.addWidget(btn)
        logs_btn = QtWidgets.QPushButton("Show Logs")
        logs_btn.clicked.connect(self.show_selected_logs)
        actions.addWidget(logs_btn)
        actions.addStretch(1)

        bottom = QtWidgets.QWidget()
        bottom_layout = QtWidgets.QVBoxLayout(bottom)
        bottom_layout.addWidget(QtWidgets.QLabel("Logs"))
        self.logs_view = QtWidgets.QPlainTextEdit()
        self.logs_view.setReadOnly(True)
        bottom_layout.addWidget(self.logs_view, 1)
        split.addWidget(bottom)
        split.setSizes([430, 240])

        return tab

    def _build_disk_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)

        controls = QtWidgets.QHBoxLayout()
        layout.addLayout(controls)
        controls.addWidget(QtWidgets.QLabel("Path"))
        self.path_entry = QtWidgets.QLineEdit(str(self.settings.get("scan_path", str(Path.home()))))
        self.path_entry.returnPressed.connect(self.scan_disk)
        controls.addWidget(self.path_entry, 1)
        self.hidden_check = QtWidgets.QCheckBox("Show hidden")
        self.hidden_check.setChecked(bool(self.settings.get("show_hidden", False)))
        self.hidden_check.toggled.connect(self._save_disk_settings)
        controls.addWidget(self.hidden_check)
        scan_btn = QtWidgets.QPushButton("Scan")
        scan_btn.clicked.connect(self.scan_disk)
        controls.addWidget(scan_btn)

        if os.name == "nt":
            self.path_entry.setText("SMART scan")
            self.path_entry.setEnabled(False)
            self.hidden_check.setEnabled(False)

        self.disk_summary = QtWidgets.QLabel("")
        layout.addWidget(self.disk_summary)

        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        layout.addWidget(split, 1)
        left = QtWidgets.QWidget()
        left_layout = QtWidgets.QVBoxLayout(left)
        left_layout.addWidget(QtWidgets.QLabel("Disk Summary"))
        self.disk_top = QtWidgets.QPlainTextEdit()
        self.disk_top.setReadOnly(True)
        left_layout.addWidget(self.disk_top, 1)
        split.addWidget(left)

        right = QtWidgets.QWidget()
        right_layout = QtWidgets.QVBoxLayout(right)
        right_layout.addWidget(QtWidgets.QLabel("SMART Details"))
        self.disk_files = QtWidgets.QPlainTextEdit()
        self.disk_files.setReadOnly(True)
        right_layout.addWidget(self.disk_files, 1)
        split.addWidget(right)
        split.setSizes([650, 650])

        return tab

    def _build_packages_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)

        actions = QtWidgets.QHBoxLayout()
        layout.addLayout(actions)
        refresh_btn = QtWidgets.QPushButton("Refresh Audit")
        refresh_btn.clicked.connect(self.refresh_packages)
        actions.addWidget(refresh_btn)
        self.btn_upgrade = QtWidgets.QPushButton("Update All")
        self.btn_upgrade.clicked.connect(self._run_winget_upgrade)
        actions.addWidget(self.btn_upgrade)
        self.include_unknown_check = QtWidgets.QCheckBox("Include unknown versions")
        self.include_unknown_check.setChecked(self.include_unknown_updates)
        self.include_unknown_check.toggled.connect(self._on_include_unknown_toggled)
        actions.addWidget(self.include_unknown_check)
        actions.addStretch(1)

        install_row = QtWidgets.QHBoxLayout()
        layout.addLayout(install_row)
        install_row.addWidget(QtWidgets.QLabel("Install package ID"))
        self.install_entry = QtWidgets.QLineEdit()
        self.install_entry.setPlaceholderText("e.g. Microsoft.VisualStudioCode")
        self.install_entry.returnPressed.connect(self._run_winget_install)
        install_row.addWidget(self.install_entry, 1)
        install_btn = QtWidgets.QPushButton("Install")
        install_btn.clicked.connect(self._run_winget_install)
        install_row.addWidget(install_btn)

        self.pkg_detected = QtWidgets.QLabel("Manager: -")
        layout.addWidget(self.pkg_detected)
        self.pkg_view = QtWidgets.QPlainTextEdit()
        self.pkg_view.setReadOnly(True)
        layout.addWidget(self.pkg_view, 1)
        return tab

    def _set_status(self, text: str):
        self.status_label.setText(text)

    def _on_theme_changed(self, theme_name: str):
        self.settings["theme"] = theme_name
        save_settings(self.settings)
        self._apply_theme(theme_name)

    def _apply_theme(self, theme_name: str):
        dark = theme_name != "light"
        if dark:
            self.setStyleSheet(
                """
                QMainWindow { background-color: #0f172a; }
                QWidget { color: #f8fafc; }
                QPlainTextEdit, QListWidget, QLineEdit, QTabWidget::pane, QComboBox {
                    background-color: #1e293b;
                    border: 1px solid #334155;
                    border-radius: 10px;
                    padding: 6px;
                }
                QPushButton {
                    background-color: #3b82f6;
                    border: 0;
                    border-radius: 10px;
                    padding: 8px 12px;
                    color: white;
                    font-weight: 600;
                }
                QPushButton:hover { background-color: #2563eb; }
                QTabBar::tab {
                    background: #334155;
                    color: #e2e8f0;
                    padding: 8px 10px;
                    border-top-left-radius: 8px;
                    border-top-right-radius: 8px;
                    margin-right: 4px;
                }
                QTabBar::tab:selected { background: #3b82f6; color: white; }
                """
            )
        else:
            self.setStyleSheet("")

    def _save_service_settings(self):
        self.settings["service_search"] = self.service_search.text().strip()
        self.settings["service_state_filter"] = self.service_state.currentText()
        save_settings(self.settings)

    def _save_disk_settings(self):
        if os.name != "nt":
            self.settings["scan_path"] = self.path_entry.text().strip()
            self.settings["show_hidden"] = bool(self.hidden_check.isChecked())
        save_settings(self.settings)

    def _on_include_unknown_toggled(self, checked: bool):
        self.include_unknown_updates = bool(checked)
        self.settings["include_unknown_updates"] = self.include_unknown_updates
        save_settings(self.settings)

    def _selected_service(self) -> str:
        item = self.service_list.currentItem()
        if item is None:
            return ""
        unit = item.data(QtCore.Qt.ItemDataRole.UserRole)
        return str(unit).strip() if unit else ""

    def refresh_services(self):
        if not has_systemd():
            self.logs_view.setPlainText("Service tools are not available on this machine.")
            self._set_status("Service tools not found")
            return
        self._save_service_settings()
        search = self.settings.get("service_search", "")
        state_filter = self.settings.get("service_state_filter", "all")
        self._set_status("Refreshing services...")

        def task():
            rows = list_services(str(search), str(state_filter))
            self.services_ready.emit(rows)

        threading.Thread(target=task, daemon=True).start()

    def _render_services(self, rows):
        self.service_list.clear()
        for row in rows:
            text = f"{row.unit} | {row.active}/{row.sub} | {row.description}"
            item = QtWidgets.QListWidgetItem(text)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, row.unit)
            self.service_list.addItem(item)
        if not rows:
            self.logs_view.setPlainText("No services returned. Check admin permissions and PowerShell/CIM availability.")
        self._set_status(f"Loaded {len(rows)} services")

    def _on_service_selected(self):
        unit = self._selected_service()
        if unit:
            self._set_status(f"Selected service: {unit}")

    def _do_service_action(self, action: str):
        unit = self._selected_service()
        if not unit:
            self._set_status("Select a service first")
            return
        self._set_status(f"Running {action} on {unit}...")

        def task():
            ok, msg = run_service_action(action, unit)
            self.service_action_done.emit(ok, msg)

        threading.Thread(target=task, daemon=True).start()

    def _on_service_action_done(self, ok: bool, msg: str):
        self._set_status(msg)
        if not ok:
            self.logs_view.setPlainText(msg)
        self.refresh_services()

    def show_selected_logs(self):
        unit = self._selected_service()
        if not unit:
            self._set_status("Select a service first")
            return
        self._set_status(f"Loading logs for {unit}...")

        def task():
            logs = read_service_logs(unit)
            self.logs_ready.emit(unit, logs)

        threading.Thread(target=task, daemon=True).start()

    def _on_logs_ready(self, unit: str, logs: str):
        self.logs_view.setPlainText(logs)
        self._set_status(f"Logs loaded for {unit}")

    def scan_disk(self):
        self._save_disk_settings()
        path = str(self.settings.get("scan_path", str(Path.home()))).strip()
        show_hidden = bool(self.settings.get("show_hidden", False))
        self._set_status("Scanning disk...")

        def task():
            try:
                top, files, root = scan_disk(path, show_hidden=show_hidden)
                self.disk_ready.emit(root, top, files)
            except Exception as exc:  # noqa: BLE001
                self.status_error.emit(f"Disk scan failed: {exc}")

        threading.Thread(target=task, daemon=True).start()

    def _render_disk(self, root: Path, top, files):
        if os.name == "nt":
            top_lines = [f"{human_size(item.size):>10}  {item.path}" for item in top[:250]]
            file_lines = [f"{item.path}" for item in files[:400]]
        else:
            top_lines = [f"{item.item_type:>4}  {human_size(item.size):>10}  {item.path.name}" for item in top[:250]]
            file_lines = [f"{human_size(item.size):>10}  {item.path}" for item in files[:250]]
        self.disk_top.setPlainText("\n".join(top_lines) if top_lines else "No data")
        self.disk_files.setPlainText("\n".join(file_lines) if file_lines else "No data")
        if os.name == "nt":
            self.disk_summary.setText(f"SMART scan | disks: {len(top)} | detail lines: {len(files)}")
        else:
            self.disk_summary.setText(
                f"Scanned: {root} | Top-level items: {len(top)} | Largest files listed: {len(files)}"
            )
        self._set_status("Disk scan complete")

    def refresh_packages(self):
        self._set_status("Running package audit...")

        def task():
            managers = detect_managers()
            results = audit_all()
            self.package_ready.emit(managers, results)

        threading.Thread(target=task, daemon=True).start()

    def _render_package_audit(self, managers, results):
        self.managers = list(managers)
        self.pkg_detected.setText(f"Manager: {', '.join(self.managers) if self.managers else 'none'}")
        lines: list[str] = []
        for result in results:
            lines.append(f"[{result.manager}] {result.summary}")
            lines.append(result.details)
            lines.append("-" * 72)
        self.pkg_view.setPlainText("\n".join(lines) if lines else "Winget not detected.")
        self.btn_upgrade.setEnabled("winget" in self.managers)
        self._set_status("Package audit complete")

    def _run_winget_upgrade(self):
        if "winget" not in self.managers:
            self._set_status("Winget is not detected on this system")
            return
        include_unknown = bool(self.include_unknown_check.isChecked())
        self._set_status("Running winget update...")

        def task():
            ok, out = winget_upgrade_all(include_unknown=include_unknown)
            self.package_action_done.emit(ok, out)

        threading.Thread(target=task, daemon=True).start()

    def _run_winget_install(self):
        if "winget" not in self.managers:
            self._set_status("Winget is not detected on this system")
            return
        package_id = self.install_entry.text().strip()
        if not package_id:
            self._set_status("Enter a package ID first")
            return
        self._set_status(f"Installing {package_id}...")

        def task():
            ok, out = winget_install(package_id)
            self.package_action_done.emit(ok, out)

        threading.Thread(target=task, daemon=True).start()

    def _on_package_action_done(self, ok: bool, output: str):
        self.pkg_view.setPlainText(output or ("Done." if ok else "Failed."))
        self._set_status("Package action complete" if ok else "Package action failed")
        self.refresh_packages()


class WindowsOpsCenterApp:
    @staticmethod
    def run_app():
        app = QtWidgets.QApplication([])
        app.setStyle("Fusion")
        window = OpsCenterQtWindow()
        icon_path = Path(__file__).with_name("org.evans.LinuxOpsCenter.svg")
        if icon_path.exists():
            window.setWindowIcon(QtGui.QIcon(str(icon_path)))
        window.show()
        app.exec()

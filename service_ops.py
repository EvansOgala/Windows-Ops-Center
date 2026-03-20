import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass


@dataclass
class ServiceRow:
    unit: str
    load: str
    active: str
    sub: str
    description: str


def _run(cmd: list[str], timeout: int = 60) -> tuple[int, str]:
    try:
        completed = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return 1, str(exc)
    out = (completed.stdout or "") + (completed.stderr or "")
    return completed.returncode, out.strip()


def _is_windows() -> bool:
    return os.name == "nt"


def _is_admin() -> bool:
    if not _is_windows():
        return os.geteuid() == 0  # type: ignore[attr-defined]
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def has_systemd() -> bool:
    if _is_windows():
        return True
    return shutil.which("systemctl") is not None


def _list_windows_services() -> list[ServiceRow]:
    script = (
        "Get-CimInstance Win32_Service | "
        "Select-Object Name,DisplayName,State,StartMode | "
        "ConvertTo-Json -Compress"
    )
    code, out = _run(["powershell", "-NoProfile", "-Command", script], timeout=120)
    if code == 0 and out:
        try:
            parsed = json.loads(out)
            if isinstance(parsed, dict):
                parsed = [parsed]
            if isinstance(parsed, list):
                rows: list[ServiceRow] = []
                for item in parsed:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("Name", "")).strip()
                    state = str(item.get("State", "")).strip().lower()
                    start_mode = str(item.get("StartMode", "")).strip()
                    display_name = str(item.get("DisplayName", "")).strip() or name
                    if not name:
                        continue
                    active = "active" if state == "running" else ("inactive" if state == "stopped" else state or "inactive")
                    rows.append(ServiceRow(name, start_mode or "loaded", active, state or "unknown", display_name))
                if rows:
                    return rows
        except Exception:  # noqa: BLE001
            pass

    # Fallback: parse `sc query` if PowerShell/CIM path fails.
    code2, out2 = _run(["sc", "query", "type=", "service", "state=", "all"], timeout=120)
    if code2 != 0 or not out2:
        return []

    rows: list[ServiceRow] = []
    current_name = ""
    current_state = "unknown"
    for line in out2.splitlines():
        stripped = line.strip()
        if stripped.startswith("SERVICE_NAME:"):
            if current_name:
                active = "active" if current_state == "running" else ("inactive" if current_state == "stopped" else current_state)
                rows.append(ServiceRow(current_name, "loaded", active, current_state, current_name))
            current_name = stripped.split(":", 1)[1].strip()
            current_state = "unknown"
        elif stripped.startswith("STATE"):
            # Example: STATE              : 4  RUNNING
            parts = stripped.split()
            if parts:
                current_state = parts[-1].strip().lower()
    if current_name:
        active = "active" if current_state == "running" else ("inactive" if current_state == "stopped" else current_state)
        rows.append(ServiceRow(current_name, "loaded", active, current_state, current_name))
    return rows


def list_services(search: str = "", state_filter: str = "all", limit: int = 700) -> list[ServiceRow]:
    search_text = search.strip().lower()
    rows: list[ServiceRow]
    if _is_windows():
        rows = _list_windows_services()
    else:
        if not shutil.which("systemctl"):
            return []
        code, out = _run(["systemctl", "list-units", "--type=service", "--all", "--no-pager", "--no-legend"], timeout=90)
        if code != 0:
            return []
        rows = []
        for line in out.splitlines():
            parts = line.strip().split(None, 4)
            if len(parts) < 5:
                continue
            rows.append(ServiceRow(parts[0], parts[1], parts[2], parts[3], parts[4]))

    filtered: list[ServiceRow] = []
    for row in rows:
        if state_filter == "running" and row.active != "active":
            continue
        if state_filter == "failed" and row.active != "failed":
            continue
        if state_filter == "inactive" and row.active not in {"inactive", "dead"}:
            continue
        if search_text and search_text not in f"{row.unit} {row.description}".lower():
            continue
        filtered.append(row)
        if len(filtered) >= limit:
            break
    filtered.sort(key=lambda r: (r.active != "failed", r.active != "active", r.unit.lower()))
    return filtered


def run_service_action(action: str, unit: str) -> tuple[bool, str]:
    allowed = {"start", "stop", "restart", "enable", "disable"}
    if action not in allowed:
        return False, f"Unsupported action: {action}"

    if _is_windows():
        unit = re.sub(r"\s*\|.*$", "", (unit or "").strip())
        unit = unit.strip().strip('"').strip("'")
        if not unit:
            return False, "No service selected."
        if not _is_admin():
            return False, "Administrator access required. Restart app as Administrator."
        if action == "start":
            code, out = _run(["net", "start", unit], timeout=180)
            if code == 0:
                return True, f"Start succeeded for {unit}."
            return False, out or "Service action failed."
        elif action == "stop":
            code, out = _run(["net", "stop", unit], timeout=180)
            if code == 0:
                return True, f"Stop succeeded for {unit}."
            return False, out or "Service action failed."
        elif action == "restart":
            code1, out1 = _run(["net", "stop", unit], timeout=180)
            if code1 != 0:
                return False, out1 or f"Failed to stop {unit}."
            code2, out2 = _run(["net", "start", unit], timeout=180)
            if code2 == 0:
                return True, f"Restart succeeded for {unit}."
            return False, out2 or f"Failed to start {unit}."
        elif action == "enable":
            code, out = _run(["sc", "config", unit, "start=", "auto"], timeout=180)
            if code == 0:
                return True, f"Enable succeeded for {unit}."
            return False, out or "Service action failed."
        else:
            code, out = _run(["sc", "config", unit, "start=", "disabled"], timeout=180)
            if code == 0:
                return True, f"Disable succeeded for {unit}."
            return False, out or "Service action failed."

    if not shutil.which("systemctl"):
        return False, "systemctl is not available on this machine."
    cmd = ["pkexec", "systemctl", action, unit] if shutil.which("pkexec") else ["systemctl", action, unit]
    code, out = _run(cmd, timeout=120)
    if code == 0:
        return True, f"{action.title()} succeeded for {unit}."
    return False, out or "Service action failed."


def read_service_logs(unit: str, lines: int = 120) -> str:
    lines = max(20, min(1000, int(lines)))
    if _is_windows():
        script = (
            "$svc = Get-Service -Name '" + unit + "' -ErrorAction SilentlyContinue; "
            "if (-not $svc) { Write-Output 'Service not found.'; exit 0 }; "
            "Write-Output ('Name: ' + $svc.Name); "
            "Write-Output ('Status: ' + $svc.Status); "
            "Write-Output ('StartType: ' + $svc.StartType); "
            "Write-Output ''; "
            "Get-WinEvent -LogName System -MaxEvents " + str(lines) + " | "
            "Where-Object { $_.ProviderName -match 'Service Control Manager' -and $_.Message -match '" + unit + "' } | "
            "Select-Object TimeCreated, Id, LevelDisplayName, Message | Format-List"
        )
        code, out = _run(["powershell", "-NoProfile", "-Command", script], timeout=120)
        return out or ("Failed to query logs." if code != 0 else "No logs available.")

    if not shutil.which("journalctl"):
        return "journalctl is not available."
    code, out = _run(["journalctl", "-u", unit, "-n", str(lines), "--no-pager", "-o", "short-iso"], timeout=90)
    if code == 0 and out:
        return out
    code2, out2 = _run(["systemctl", "status", unit, "--no-pager"], timeout=60)
    return out or out2 or "No logs available."

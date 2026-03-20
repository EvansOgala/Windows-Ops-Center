import os
import shutil
import subprocess
from dataclasses import dataclass


@dataclass
class AuditResult:
    manager: str
    summary: str
    details: str


def _run(cmd: list[str], timeout: int = 120) -> tuple[int, str]:
    try:
        c = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return 1, str(exc)
    out = (c.stdout or "") + (c.stderr or "")
    return c.returncode, out.strip()


def _is_windows() -> bool:
    return os.name == "nt"


def detect_managers() -> list[str]:
    if _is_windows():
        return ["winget"] if shutil.which("winget") else []
    return []


def _winget_upgrade_list() -> tuple[int, str]:
    return _run(["winget", "upgrade", "--accept-source-agreements"], timeout=180)


def _audit_winget() -> AuditResult:
    code, output = _winget_upgrade_list()
    lines = [l for l in output.splitlines() if l.strip()]
    upgrade_lines = [l for l in lines if "|" in l]
    summary = f"upgrades-detected={max(0, len(upgrade_lines) - 1)}"
    details = [
        "Check updates: winget upgrade --accept-source-agreements",
        "Update all: winget upgrade --all --accept-source-agreements --accept-package-agreements",
        "Update all + unknown versions: winget upgrade --all --include-unknown --accept-source-agreements --accept-package-agreements",
    ]
    if code != 0 and output:
        details.append("\nCommand output:\n" + output[:12000])
    elif output:
        details.append("\nUpgrade output:\n" + output[:12000])
    return AuditResult("winget", summary, "\n".join(details))


def audit_all() -> list[AuditResult]:
    if "winget" not in detect_managers():
        return []
    return [_audit_winget()]


def winget_upgrade_all(include_unknown: bool = False) -> tuple[bool, str]:
    cmd = [
        "winget",
        "upgrade",
        "--all",
        "--accept-source-agreements",
        "--accept-package-agreements",
    ]
    if include_unknown:
        cmd.append("--include-unknown")
    code, out = _run(cmd, timeout=1800)
    if code == 0:
        return True, out or "Winget update completed."
    return False, out or "Winget update failed."


def winget_install(package_id: str) -> tuple[bool, str]:
    pid = (package_id or "").strip()
    if not pid:
        return False, "Package ID cannot be empty."
    cmd = [
        "winget",
        "install",
        "--id",
        pid,
        "--accept-source-agreements",
        "--accept-package-agreements",
    ]
    code, out = _run(cmd, timeout=1800)
    if code == 0:
        return True, out or f"Installed {pid}."
    return False, out or f"Install failed for {pid}."


def launch_in_terminal(command: str, title: str = "Ops Center") -> tuple[bool, str]:
    cmd = ["cmd", "/c", "start", title, "cmd", "/k", command]
    try:
        subprocess.Popen(cmd)
        return True, f"Launched in terminal: {command}"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def recommended_system_upgrade(managers: list[str]) -> str:
    if "winget" in managers:
        return "winget upgrade --all --accept-source-agreements --accept-package-agreements"
    return ""


def recommended_cleanup(managers: list[str]) -> str:
    if "winget" in managers:
        return "winget source update"
    return ""

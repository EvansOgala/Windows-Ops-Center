import heapq
import os
import re
import shutil
import subprocess
import ctypes
from dataclasses import dataclass
from pathlib import Path


@dataclass
class DiskItem:
    path: Path
    size: int
    item_type: str


def human_size(num: int) -> str:
    size = float(max(0, num))
    for unit in ["B", "KB", "MB", "GB", "TB", "PB"]:
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} EB"


def _run(cmd: list[str], timeout: int = 120) -> tuple[int, str]:
    try:
        c = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return 1, str(exc)
    out = (c.stdout or "") + (c.stderr or "")
    return c.returncode, out.strip()


def _scan_windows_smart() -> tuple[list[DiskItem], list[DiskItem], Path]:
    if shutil.which("smartctl") is None:
        msg = "smartctl not found. Install smartmontools and ensure smartctl is in PATH."
        return [DiskItem(Path(msg), 0, "disk")], [], Path("C:/")

    code, out = _run(["smartctl", "--scan-open"], timeout=30)
    if code != 0 or not out:
        return [DiskItem(Path("No devices detected by smartctl."), 0, "disk")], [], Path("C:/")

    devices: list[tuple[str, list[str], str]] = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split("#", 1)
        dev_part = parts[0].strip()
        desc = parts[1].strip() if len(parts) > 1 else ""
        if not dev_part:
            continue
        tokens = dev_part.split()
        dev = tokens[0].strip()
        extra_args = [t.strip() for t in tokens[1:] if t.strip()]
        if dev:
            devices.append((dev, extra_args, desc))

    top: list[DiskItem] = []
    details: list[DiskItem] = []
    cap_re = re.compile(r"User Capacity:\s*([\d,]+)\s*bytes", re.IGNORECASE)
    temp_re = re.compile(r"Temperature[^:]*:\s*([0-9]+)", re.IGNORECASE)
    pow_re = re.compile(r"Power_On_Hours[^0-9]*([0-9]+)")
    health_re = re.compile(r"SMART overall-health.*?:\s*(.+)$", re.IGNORECASE | re.MULTILINE)

    drive_items = _windows_drive_usage_items()
    if drive_items:
        top.extend(drive_items)

    for dev, extra_args, desc in devices:
        code2, raw = _run(["smartctl", "-a", dev, *extra_args], timeout=90)
        text = raw if raw else ""
        cap = 0
        m = cap_re.search(text.replace("\r", ""))
        if m:
            cap = int(m.group(1).replace(",", ""))

        health = "unknown"
        hm = health_re.search(text)
        if hm:
            health = hm.group(1).strip()
        elif "PASSED" in text:
            health = "PASSED"
        elif "FAILED" in text:
            health = "FAILED"

        temp = "N/A"
        tm = temp_re.search(text)
        if tm:
            temp = f"{tm.group(1)}C"

        hours = "N/A"
        pm = pow_re.search(text)
        if pm:
            hours = pm.group(1)

        mode = " ".join(extra_args).strip()
        summary = f"{dev}{(' ' + mode) if mode else ''} | health={health} | temp={temp} | hours={hours}"
        if desc:
            summary += f" | {desc}"
        top.append(DiskItem(Path(summary), cap, "disk"))

        detail_head = f"==== {dev} ===="
        details.append(DiskItem(Path(detail_head), 0, "detail"))
        if code2 != 0 and not text:
            details.append(DiskItem(Path("Failed to query SMART details."), 0, "detail"))
        else:
            for line in text.splitlines()[:160]:
                details.append(DiskItem(Path(line if line.strip() else " "), 0, "detail"))

    top.sort(key=lambda d: d.size, reverse=True)
    return top, details, Path("C:/")


def _windows_drive_usage_items() -> list[DiskItem]:
    items: list[DiskItem] = []
    try:
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    except Exception:  # noqa: BLE001
        return items
    for i in range(26):
        if not (bitmask & (1 << i)):
            continue
        drive = f"{chr(65 + i)}:\\"
        try:
            usage = shutil.disk_usage(drive)
        except Exception:  # noqa: BLE001
            continue
        used = usage.total - usage.free
        text = f"{drive} | total={human_size(usage.total)} | used={human_size(used)} | free={human_size(usage.free)}"
        items.append(DiskItem(Path(text), int(usage.total), "drive"))
    return items


def _is_hidden(path: Path, root: Path) -> bool:
    try:
        rel = path.relative_to(root)
    except ValueError:
        return False
    return any(part.startswith(".") for part in rel.parts if part not in {".", ".."})


def _safe_file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _dir_size(path: Path, root: Path, show_hidden: bool) -> int:
    total = 0
    for dirpath, dirnames, filenames in os.walk(path, topdown=True, onerror=lambda _e: None):
        base = Path(dirpath)
        if not show_hidden:
            dirnames[:] = [d for d in dirnames if not _is_hidden(base / d, root)]
        for name in filenames:
            fp = base / name
            if not show_hidden and _is_hidden(fp, root):
                continue
            total += _safe_file_size(fp)
    return total


def summarize_top_level(root: Path, show_hidden: bool = False) -> list[DiskItem]:
    root = root.expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Path is not a directory: {root}")
    items: list[DiskItem] = []
    for entry in root.iterdir():
        if not show_hidden and entry.name.startswith("."):
            continue
        if entry.is_symlink():
            continue
        if entry.is_dir():
            size = _dir_size(entry, root, show_hidden)
            item_type = "dir"
        else:
            size = _safe_file_size(entry)
            item_type = "file"
        items.append(DiskItem(path=entry, size=size, item_type=item_type))
    items.sort(key=lambda i: i.size, reverse=True)
    return items


def largest_files(root: Path, show_hidden: bool = False, limit: int = 120) -> list[DiskItem]:
    root = root.expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Path is not a directory: {root}")
    limit = max(10, min(1000, int(limit)))
    heap: list[tuple[int, str]] = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, onerror=lambda _e: None):
        base = Path(dirpath)
        if not show_hidden:
            dirnames[:] = [d for d in dirnames if not _is_hidden(base / d, root)]
        for name in filenames:
            path = base / name
            if not show_hidden and _is_hidden(path, root):
                continue
            size = _safe_file_size(path)
            key = str(path)
            if len(heap) < limit:
                heapq.heappush(heap, (size, key))
            elif size > heap[0][0]:
                heapq.heapreplace(heap, (size, key))
    out = [DiskItem(path=Path(p), size=s, item_type="file") for s, p in heap]
    out.sort(key=lambda i: i.size, reverse=True)
    return out


def scan_disk(path: str, show_hidden: bool = False) -> tuple[list[DiskItem], list[DiskItem], Path]:
    if os.name == "nt":
        return _scan_windows_smart()
    root = Path(path).expanduser().resolve()
    top = summarize_top_level(root, show_hidden=show_hidden)
    files = largest_files(root, show_hidden=show_hidden, limit=150)
    return top, files, root

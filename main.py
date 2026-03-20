import os
import sys


def _ensure_windows_admin():
    if os.name != "nt":
        return
    import ctypes

    if ctypes.windll.shell32.IsUserAnAdmin():
        return
    script_path = os.path.abspath(__file__)
    if getattr(sys, "frozen", False):
        executable = sys.executable
        params = ""
    else:
        executable = sys.executable
        params = f'"{script_path}"'
    result = ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, params, None, 1)
    if int(result) > 32:
        raise SystemExit(0)
    raise SystemExit("Administrator access is required for service control.")


def _run_linux():
    from ui import LinuxOpsCenterApp

    app = LinuxOpsCenterApp()
    app.run(None)


def _run_windows():
    from pyside_ui import WindowsOpsCenterApp

    WindowsOpsCenterApp.run_app()


def main():
    if os.name == "nt":
        _ensure_windows_admin()
        _run_windows()
    else:
        _run_linux()


if __name__ == "__main__":
    main()

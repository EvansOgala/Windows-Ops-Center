[# Windows Ops Center

Cross-platform operations dashboard for service control, disk auditing, and package maintenance.

## Features

- Service browser with start/stop/restart/enable/disable actions (UAC prompt when needed)
- Service log viewer
- SMART disk health scan via `smartctl`
- Drive space scan (total/used/free per Windows drive)
- Winget package audit, install, and update workflow
- Update option to include packages with unknown current versions
- Theme switch and persisted settings

## Dependencies

### Windows (PySide6 UI)

```powershell
py -m pip install --upgrade pip
py -m pip install PySide6 PySide6-Addons
```

Install Windows tools used by the app:

- `winget` (usually preinstalled)
- `smartctl` (from Smartmontools)

```powershell
winget install smartmontools.smartmontools
```

### Linux (GTK4 UI)

#### Arch Linux / Nyarch

```bash
sudo pacman -S --needed python python-gobject gtk4 systemd xdg-utils polkit
```

#### Debian / Ubuntu

```bash
sudo apt update
sudo apt install -y python3 python3-gi gir1.2-gtk-4.0 systemd xdg-utils policykit-1 xterm
```

#### Fedora

```bash
sudo dnf install -y python3 python3-gobject gtk4 systemd xdg-utils polkit xterm
```

## Run From Source

### Windows

```powershell
cd C:\Users\your-username\Documents\windows-ops-center
py main.py
```

On Windows, the app requests Administrator elevation at launch for service operations.

### Linux

```bash
cd /home/'your username'/Documents/windows-ops-center
python3 main.py
```

## Build Windows EXE (PyInstaller)

### Build requirements

```powershell
py -m pip install --upgrade pip pyinstaller
py -m pip install PySide6 PySide6-Addons
```

Make sure `smartctl` is installed on the target machine:

```powershell
winget install smartmontools.smartmontools
```

### Build command

```powershell
cd C:\Users\your-username\Documents\windows-ops-center
build-windows.bat
```

Output:

- `dist\WindowsOpsCenter\WindowsOpsCenter.exe`

Optional icon:

- Drop `app_icon.ico` in the project root before build.

## Build AppImage (Linux)

### Build requirements

```bash
python3 -m pip install --user pyinstaller
```

Install `appimagetool` in `PATH`, or place one of these files in `./tools/`:

- `appimagetool.AppImage`
- `appimagetool-x86_64.AppImage`

### Build command

```bash
cd /home/'your username'/Documents/windows-ops-center
chmod +x build-appimage.sh
./build-appimage.sh
```

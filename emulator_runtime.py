"""Find the same emulator installations from the launcher and installer."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

import config


FLATPAK_APPS = {
    "pcsx2": "net.pcsx2.PCSX2",
    "dolphin": "org.DolphinEmu.dolphin-emu",
    "xemu": "app.xemu.xemu",
}
LINUX_ALTERNATIVES = {
    "pcsx2": ("pcsx2-qt",),
    "dolphin": ("dolphin-emu-qt6", "dolphin-emu-qt"),
    "xenia": ("xenia_canary", "xenia-canary", "xenia_canary_linux.AppImage"),
}
APPIMAGE_NAMES = {
    "pcsx2": "pcsx2.AppImage",
    "dolphin": "dolphin-emu.AppImage",
    "dolphinW": "dolphin-emu.AppImage",
    "xemu": "xemu.AppImage",
    "xenia": "xenia_canary_linux.AppImage",
}


def data_home():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")


def managed_appimage(key):
    return data_home() / "emubridge" / APPIMAGE_NAMES[key]


def find_emulator(key):
    """Return (installation type, command prefix), or (None, [])."""
    executable = os.path.expanduser(config.EMULATORS[key]["exe"])
    if path := shutil.which(executable):
        return "native", [path]
    if not sys.platform.startswith("linux"):
        return None, []

    for candidate in LINUX_ALTERNATIVES.get(key, ()):
        if path := shutil.which(candidate):
            return "native", [path]

    if path := shutil.which(managed_appimage(key)):
        return "appimage", [path]

    app_id = FLATPAK_APPS.get(key)
    if app_id and (flatpak := shutil.which("flatpak")):
        result = subprocess.run([flatpak, "info", app_id], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        if result.returncode == 0:
            return "flatpak", [flatpak, "run", app_id]
    return None, []

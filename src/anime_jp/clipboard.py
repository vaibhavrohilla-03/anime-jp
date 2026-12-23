"""Clipboard support: native tools per platform, with an OSC 52 terminal fallback."""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys


def _run(cmd: list[str], data: bytes) -> bool:
    try:
        result = subprocess.run(cmd, input=data, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _powershell_exe() -> str | None:
    return shutil.which("powershell") or shutil.which("pwsh")


def _candidates() -> list[str]:
    """Clipboard tool backends available on this platform/environment, in preference order."""
    candidates: list[str] = []
    if sys.platform == "darwin":
        if shutil.which("pbcopy"):
            candidates.append("pbcopy")
    elif sys.platform == "win32":
        if shutil.which("clip"):
            candidates.append("clip")
        if _powershell_exe():
            candidates.append("powershell")
    else:
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
            candidates.append("wl-copy")
        if os.environ.get("DISPLAY") and shutil.which("xclip"):
            candidates.append("xclip")
        if shutil.which("xsel"):
            candidates.append("xsel")
    return candidates


def _osc52_sequence(text: str) -> str:
    payload = base64.b64encode(text.encode("utf-8")).decode("ascii")
    return f"\033]52;c;{payload}\a"


def _osc52_available() -> bool:
    """True when the OSC 52 escape can be written to a terminal device."""
    try:
        if sys.platform == "win32":
            if sys.stdout.isatty():
                return True
            with open("CONOUT$", "w", encoding="ascii"):
                return True
        with open("/dev/tty", "w", encoding="ascii"):
            return True
    except (OSError, ValueError, AttributeError):
        return False


def _osc52(text: str) -> bool:
    """Write the OSC 52 copy sequence to the controlling terminal (works over SSH)."""
    sequence = _osc52_sequence(text)
    try:
        if sys.platform == "win32":
            if sys.stdout.isatty():
                sys.stdout.write(sequence)
                sys.stdout.flush()
                return True
            with open("CONOUT$", "w", encoding="ascii") as console:
                console.write(sequence)
                console.flush()
            return True
        with open("/dev/tty", "w", encoding="ascii") as tty:
            tty.write(sequence)
            tty.flush()
        return True
    except (OSError, ValueError, AttributeError):
        return False


def has_clipboard() -> bool:
    """True when copying to the clipboard has a chance of working here."""
    return bool(_candidates()) or _osc52_available()


def copy_to_clipboard(text: str) -> bool:
    """Copy text to the system clipboard (or OSC 52). True when a backend succeeded."""
    utf8 = text.encode("utf-8")
    for name in _candidates():
        if name == "pbcopy" and _run([shutil.which("pbcopy") or "pbcopy"], utf8):
            return True
        if name == "wl-copy" and _run([shutil.which("wl-copy") or "wl-copy"], utf8):
            return True
        if name == "xclip" and _run(
            [shutil.which("xclip") or "xclip", "-selection", "clipboard", "-i"], utf8
        ):
            return True
        if name == "xsel" and _run(
            [shutil.which("xsel") or "xsel", "--clipboard", "--input"], utf8
        ):
            return True
        if name == "clip":
            # clip.exe decodes redirected stdin with the console code page, so it mangles
            # non-ASCII text; only use it for ASCII (URLs) and let PowerShell handle Unicode.
            try:
                ascii_data = text.encode("ascii")
            except UnicodeEncodeError:
                continue
            if _run([shutil.which("clip") or "clip"], ascii_data):
                return True
        if name == "powershell":
            exe = _powershell_exe()
            if exe and _run(
                [
                    exe, "-NoProfile", "-NonInteractive", "-Command",
                    "[Console]::InputEncoding=[Text.Encoding]::UTF8; "
                    "Set-Clipboard -Value ([Console]::In.ReadToEnd())",
                ],
                utf8,
            ):
                return True
    return _osc52(text)

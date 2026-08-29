"""Locating and invoking the external binaries (ffmpeg / ffprobe).

winget installs ffmpeg but does not refresh PATH for already-running shells,
so we look in the WinGet package directories as well as PATH.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
from functools import lru_cache

_LOCAL = os.path.expanduser("~/AppData/Local")

_SEARCH_GLOBS = [
    os.path.join(_LOCAL, "Microsoft/WinGet/Links/{exe}.exe"),
    os.path.join(_LOCAL, "Microsoft/WinGet/Packages/Gyan.FFmpeg*/*/bin/{exe}.exe"),
    os.path.join(_LOCAL, "Microsoft/WinGet/Packages/BtbN.FFmpeg*/*/bin/{exe}.exe"),
    "C:/ffmpeg/bin/{exe}.exe",
    "C:/Program Files/ffmpeg/bin/{exe}.exe",
]


class ToolMissing(RuntimeError):
    pass


@lru_cache(maxsize=8)
def find(exe: str) -> str:
    """Return an absolute path to `exe`, searching PATH then known install dirs."""
    hit = shutil.which(exe)
    if hit:
        return hit

    for pattern in _SEARCH_GLOBS:
        for candidate in sorted(glob.glob(pattern.format(exe=exe)), reverse=True):
            if os.path.isfile(candidate):
                return candidate

    raise ToolMissing(
        f"Could not find '{exe}'.\n"
        f"  Install it with:  winget install --id Gyan.FFmpeg -e\n"
        f"  Then restart your shell, or set N2V_FFMPEG / N2V_FFPROBE to the full path."
    )


def ffmpeg() -> str:
    return os.environ.get("N2V_FFMPEG") or find("ffmpeg")


def ffprobe() -> str:
    return os.environ.get("N2V_FFPROBE") or find("ffprobe")


def run(cmd: list[str], cwd: str | None = None, quiet: bool = True) -> str:
    """Run a command, raising with captured stderr on failure."""
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or "").strip().splitlines()[-25:])
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(cmd[:3])} ...\n{tail}")
    if not quiet and proc.stderr:
        print(proc.stderr)
    return proc.stdout


def duration(path: str, cwd: str | None = None) -> float:
    """Exact media duration in seconds, via ffprobe."""
    out = run(
        [
            ffprobe(), "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=nw=1:nk=1",
            path,
        ],
        cwd=cwd,
    )
    return float(out.strip())

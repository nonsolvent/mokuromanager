"""Stopping a process together with the processes it started."""
from __future__ import annotations

import os
import signal
import subprocess

WINDOWS = os.name == "nt"


def new_group() -> dict:
    """Popen options that put the process (and what it starts) into a group of its own, for kill_tree."""
    if WINDOWS:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def kill_tree(process: subprocess.Popen) -> None:
    """Kills the process and its helpers: uv's build processes, or the Fast model's page workers.
    Needs the process started with new_group()."""
    if WINDOWS:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):  # macOS says the latter about a group that just ended
            pass
    process.kill()


_physical_cores: int | None = None


def physical_cores() -> int:
    """CPU cores, not counting the second thread of a core (SMT/Hyper-Threading). Falls back to the
    logical count. Only the Linux part is tested; macOS and Windows ask the system."""
    global _physical_cores
    if _physical_cores is None:
        _physical_cores = _count_physical_cores() or os.cpu_count() or 1
    return _physical_cores


def _count_physical_cores() -> int | None:
    import sys
    from pathlib import Path

    try:
        if sys.platform.startswith("linux"):
            cpus = Path("/sys/devices/system/cpu")
            for name in ("core_cpus_list", "thread_siblings_list"):  # newer kernels, older kernels
                cores = {p.read_text().strip() for p in cpus.glob(f"cpu[0-9]*/topology/{name}")}
                if cores:
                    return len(cores)
        elif sys.platform == "darwin":
            result = subprocess.run(["sysctl", "-n", "hw.physicalcpu"], capture_output=True, text=True, timeout=10)
            return int(result.stdout.strip())
        elif WINDOWS:
            command = "(Get-CimInstance Win32_Processor | Measure-Object -Property NumberOfCores -Sum).Sum"
            result = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                capture_output=True, text=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return int(result.stdout.strip())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return None

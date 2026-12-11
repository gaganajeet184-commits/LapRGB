"""Windows startup integration.

The old HKCU Run key launched the app unelevated and caused a UAC prompt at
login.  A per-user scheduled task with ``RunLevel Highest`` starts the app
elevated, in the interactive session, and with ``--minimized`` so only the
tray icon appears.  The task is registered from the already-elevated app, so
Windows never asks for consent again.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from .constants import STARTUP_TASK_NAME
from .log import get_logger

log = get_logger("startup")

TASK_NAME = STARTUP_TASK_NAME
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _startup_command() -> tuple[str, str, str]:
    """Return (executable, arguments, working directory) for the task."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        return str(exe), "--elevated --minimized", str(exe.parent)

    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    if not pythonw.exists():
        pythonw = python
    script = Path(sys.argv[0]).resolve()
    return str(pythonw), f'"{script}" --elevated --minimized', str(script.parent)


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _run_powershell(script: str, timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=flags,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(detail or f"PowerShell exited with {result.returncode}")
    return result


def apply_startup(enabled: bool) -> None:
    """Create/remove the elevated tray-only startup task.

    The HKCU Run value from older builds is always removed.  Raising an
    exception lets the Settings UI restore the checkbox and show the reason.
    """
    exe, arguments, workdir = _startup_command()
    if enabled:
        script = f"""
$ErrorActionPreference = 'Stop'
$task = {_ps_quote(TASK_NAME)}
$legacyTask = 'LapRGB 3-Zone'
Unregister-ScheduledTask -TaskName $legacyTask -Confirm:$false -ErrorAction SilentlyContinue
$exe = {_ps_quote(exe)}
$arguments = {_ps_quote(arguments)}
$workdir = {_ps_quote(workdir)}
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $exe -Argument $arguments -WorkingDirectory $workdir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
$runKey = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run'
Remove-ItemProperty -Path $runKey -Name $task -ErrorAction SilentlyContinue
exit 0
"""
    else:
        script = f"""
$ErrorActionPreference = 'Stop'
$task = {_ps_quote(TASK_NAME)}
$legacyTask = 'LapRGB 3-Zone'
Unregister-ScheduledTask -TaskName $legacyTask -Confirm:$false -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
$runKey = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run'
Remove-ItemProperty -Path $runKey -Name $task -ErrorAction SilentlyContinue
exit 0
"""
    log.info("Applying startup task (enabled=%s): %s %s", enabled, exe, arguments)
    _run_powershell(script)
    log.info("Startup task updated")


def sync_existing_startup() -> None:
    """Bring an existing install up to date without surfacing an error twice."""
    try:
        apply_startup(True)
    except Exception:
        log.exception("Could not sync the existing startup task")

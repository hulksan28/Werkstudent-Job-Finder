"""Windows Task Scheduler integration: run a refresh every N days, even when the window is closed.

The task runs as the current user (no admin rights, no password), only when that user is logged on,
catches up after a missed run (StartWhenAvailable) and only runs when the network is available.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from .config import TASK_NAME

_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def _ps(script: str, timeout: int = 60) -> tuple[int, str]:
    proc = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                           "-Command", script], capture_output=True, text=True, timeout=timeout,
                          creationflags=_FLAGS, errors="replace")
    return proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()


def _q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def task_command(data_dir: Path) -> tuple[str, str]:
    """(program, arguments) that performs one headless refresh."""
    if getattr(sys, "frozen", False):
        return sys.executable, f'--run-once --scheduled --data-dir "{data_dir}"'
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pythonw if pythonw.exists() else sys.executable)
    root = Path(__file__).resolve().parent.parent
    return exe, f'"{root / "run.py"}" --run-once --scheduled --data-dir "{data_dir}"'


def build_install_script(every_days: int, at: str, data_dir: Path) -> str:
    program, args = task_command(data_dir)
    hh, mm = at.split(":")
    return (
        f"$a = New-ScheduledTaskAction -Execute {_q(program)} -Argument {_q(args)}\n"
        f"$t = New-ScheduledTaskTrigger -Daily -DaysInterval {int(every_days)} -At ([datetime]::Today.AddHours({int(hh)}).AddMinutes({int(mm)}))\n"
        "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)\n"
        "$p = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited\n"
        f"Register-ScheduledTask -TaskName {_q(TASK_NAME)} -Action $a -Trigger $t -Settings $s -Principal $p "
        "-Description 'Werkstudent Finder: refresh jobs and tailor documents' -Force | Out-Null\n"
        f"Write-Output ('Scheduled: every {int(every_days)} day(s) at {at}')")


def install(every_days: int, at: str, data_dir: Path) -> tuple[bool, str]:
    code, out = _ps(build_install_script(every_days, at, data_dir))
    return code == 0, out or "ok"


def remove() -> tuple[bool, str]:
    code, out = _ps(f"Unregister-ScheduledTask -TaskName {_q(TASK_NAME)} -Confirm:$false -ErrorAction Stop")
    return code == 0, out or "removed"


def status() -> dict:
    """{'installed': bool, 'next_run': str, 'last_run': str}"""
    code, out = _ps(
        f"$t = Get-ScheduledTask -TaskName {_q(TASK_NAME)} -ErrorAction SilentlyContinue; "
        "if ($t) { $i = $t | Get-ScheduledTaskInfo; "
        "Write-Output ('1|' + $i.NextRunTime + '|' + $i.LastRunTime) } else { Write-Output '0||' }")
    parts = (out.splitlines()[-1] if out else "0||").split("|")
    if code != 0 or len(parts) < 3:
        return {"installed": False, "next_run": "", "last_run": ""}
    return {"installed": parts[0] == "1", "next_run": parts[1].strip(), "last_run": parts[2].strip()}

import re
import subprocess
import time
from typing import Callable

from .proc import clean_env

Run = Callable[..., str]

SESSION_PROCESS = "^/usr/bin/python3 /usr/bin/waydroid session start"
SESSION_PROPERTIES = ("--property=KillMode=control-group", "--property=TimeoutStopSec=45s")


def run_command(command: list[str], timeout: int = 30) -> str:
    result = subprocess.run(command, env=clean_env(), text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(result.stdout.strip() or f"{' '.join(command)} failed")
    return result.stdout.strip()


def session_idle(run: Run) -> bool:
    """True when no Android session is running and none is still starting or stopping."""
    try:
        run(["pgrep", "-f", SESSION_PROCESS])
        return False
    except RuntimeError:
        pass
    return re.search(r"^Session:\s*STOPPED$", run(["waydroid", "status"], timeout=5), re.MULTILINE) is not None


def wait_until_idle(run: Run, seconds: int = 60, sleep: Callable[[float], None] = time.sleep) -> bool:
    for remaining in range(seconds, -1, -1):
        try:
            if session_idle(run):
                return True
        except (OSError, RuntimeError, subprocess.SubprocessError):
            pass
        if remaining:
            sleep(1)
    return False


def start_session_unit(run: Run, user_command: list[str], unit: str, wayland: object) -> None:
    run([
        *user_command, "systemd-run", "--user", "--collect", "--quiet", f"--unit={unit}", *SESSION_PROPERTIES,
        "env", f"WAYLAND_DISPLAY={wayland}", "waydroid", "session", "start",
    ])


class SessionDied(RuntimeError):
    """The Android session unit exited before Android became ready."""


def unit_state_command(user_command: list[str], unit: str) -> list[str]:
    return [*user_command, "systemctl", "--user", "show", unit, "--property=ActiveState", "--value"]

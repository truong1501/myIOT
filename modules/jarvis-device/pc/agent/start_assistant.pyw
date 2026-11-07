"""Runs the music agent hidden, and restarts it if it exits. To talk, open Jarvis.bat.

Started at login by a shortcut in the Windows Startup folder. A restart also covers Tailscale not being up yet.
Logs are in %LOCALAPPDATA%\\myIOT\\jarvis-agent. Only one copy runs at a time.
"""
import ctypes
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PYTHON = Path(sys.executable).with_name("python.exe")  # pythonw has no stdout to log
LOGS = Path(os.environ["LOCALAPPDATA"]) / "myIOT" / "jarvis-agent"
RESTART_SECONDS = 30
ERROR_ALREADY_EXISTS = 183
PROGRAMS = {
    "agent": [HERE / "music_agent.py"],
}


def supervise(name, args):
    log_path = LOGS / f"{name}.log"
    log_path.write_text("", encoding="utf-8")
    env = {**os.environ, "PYTHONUTF8": "1"}  # Vietnamese text would not fit the default log encoding
    while True:
        with log_path.open("a", encoding="utf-8") as log:
            log.write(f"--- start {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            log.flush()
            subprocess.run([PYTHON, "-u", *args], stdout=log, stderr=subprocess.STDOUT, cwd=args[0].parent, env=env,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        time.sleep(RESTART_SECONDS)


def main():
    ctypes.windll.kernel32.CreateMutexW(None, False, "jarvis_start_assistant")
    if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        return
    LOGS.mkdir(parents=True, exist_ok=True)
    threads = [threading.Thread(target=supervise, args=item) for item in PROGRAMS.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


if __name__ == "__main__":
    main()

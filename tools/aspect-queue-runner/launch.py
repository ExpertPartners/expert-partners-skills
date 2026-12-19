#!/usr/bin/env python3
"""Start the queue runner detached in its own session; prints its PID."""

import os
import pathlib
import subprocess
import sys
import time

from queue_settings import R, PY, RUNNER

if __name__ == '__main__':
    R.mkdir(exist_ok=True)
    pidfile = R / 'runner.pid'
    if pidfile.exists():
        old = pidfile.read_text().strip()
        cmd = subprocess.run(
            ['/bin/ps', '-ww', '-p', old, '-o', 'command='], capture_output=True, text=True
        ).stdout
        if RUNNER in cmd:
            print('already running', old)
            sys.exit(3)
    log = open(R / 'runner.log', 'a')
    pid = os.fork()
    if pid == 0:
        os.setsid()
        if os.fork() == 0:
            os.chdir(R)
            devnull = os.open(os.devnull, os.O_RDONLY)
            os.dup2(devnull, 0)
            os.dup2(log.fileno(), 1)
            os.dup2(log.fileno(), 2)
            os.execv(PY, [PY, '-u', RUNNER])
        os._exit(0)
    os.waitpid(pid, 0)
    time.sleep(3)
    print('runner pid', pidfile.read_text().strip() if pidfile.exists() else 'unknown')
    print(
        pathlib.Path(R / 'status.json').read_text()
        if (R / 'status.json').exists()
        else 'no status yet'
    )

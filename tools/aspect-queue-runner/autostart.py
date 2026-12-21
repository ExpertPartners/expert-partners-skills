#!/usr/bin/env python3
"""Print a LaunchAgent that reruns launch.py at login, so the runner restarts after a reboot.

Prints only. The incumbent installs it at the queue-drain boundary. The runner's
single ledger lock and launch.py's live-PID check keep one writer.
"""

import argparse
import os
import pathlib
import plistlib
import sys

LABEL = 'com.expertpartners.aspect-queue-runner'


def plist(python, launcher, config, log_dir, label=LABEL):
    for value in (python, launcher, config, log_dir):
        if not pathlib.Path(value).is_absolute():
            raise ValueError('absolute paths only')
    return plistlib.dumps(
        {
            'Label': label,
            'ProgramArguments': [str(python), str(launcher)],
            'WorkingDirectory': str(pathlib.Path(launcher).parent),
            'EnvironmentVariables': {'ASPECT_QUEUE_CONFIG': str(config)},
            'RunAtLoad': True,
            'KeepAlive': False,
            'AbandonProcessGroup': True,
            'ProcessType': 'Background',
            'StandardOutPath': str(pathlib.Path(log_dir) / 'autostart.log'),
            'StandardErrorPath': str(pathlib.Path(log_dir) / 'autostart.log'),
        }
    )


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--label', default=LABEL)
    a = ap.parse_args(argv)
    from queue_settings import PY, R

    launcher = pathlib.Path(__file__).resolve().with_name('launch.py')
    sys.stdout.buffer.write(plist(PY, launcher, os.environ['ASPECT_QUEUE_CONFIG'], R, a.label))
    return 0


if __name__ == '__main__':
    sys.exit(main())

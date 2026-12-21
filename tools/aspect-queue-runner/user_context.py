#!/usr/bin/env python3
"""Config-free invoking-user diagnostics, not queue or native-operation acceptance."""

import argparse
import json
import os
import pathlib
import pwd
import stat


class Refused(ValueError):
    def __init__(self, phase, message):
        super().__init__(message)
        self.phase = phase


def validate(uid, home, aspect):
    home, aspect = pathlib.Path(home), pathlib.Path(aspect)
    if type(uid) is not int or uid != os.getuid() or uid != os.geteuid():
        raise Refused('identity', 'invoking real and effective UID must match the declared user')
    if (
        not home.is_absolute()
        or '..' in home.parts
        or str(home) != pwd.getpwuid(uid).pw_dir
        or os.environ.get('HOME') != str(home)
    ):
        raise Refused('identity', 'HOME and account home must match the declared user')
    if aspect != home / '.aspect' / 'bin' / 'aspect':
        raise Refused('cli', 'Aspect must be the declared user-local CLI')
    try:
        info = aspect.stat()
    except OSError as e:
        raise Refused('cli', 'user-local CLI is not readable') from e
    if (
        not aspect.resolve().is_relative_to(home.resolve())
        or not stat.S_ISREG(info.st_mode)
        or info.st_uid != uid
        or not os.access(aspect, os.R_OK | os.X_OK)
    ):
        raise Refused('cli', 'user-local CLI ownership, path or access differs')
    return dict(uid=uid, home=str(home), aspect=str(aspect))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uid', required=True, type=int)
    parser.add_argument('--home', required=True)
    parser.add_argument('--aspect', required=True)
    args = parser.parse_args()
    receipt = dict(scope='user_context_only', operation_ready=False, runtime_bindings='not_checked')
    try:
        receipt.update(validate(args.uid, args.home, args.aspect), phase='context_checked')
    except Refused as e:
        print(json.dumps(dict(receipt, phase=e.phase, reason=str(e))))
        return 2
    print(json.dumps(receipt))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

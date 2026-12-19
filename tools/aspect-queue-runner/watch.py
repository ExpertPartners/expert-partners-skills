#!/usr/bin/env python3
"""Block until the runner publishes `target` more runner cohorts, exits, or `limit` seconds pass."""

import json
import subprocess
import sys
import time

from queue_settings import R, RUNNER


def state():
    try:
        led = json.loads((R / 'ledger.json').read_text())
    except Exception:
        return None, None
    pid = (R / 'runner.pid').read_text().strip() if (R / 'runner.pid').exists() else ''
    cmd = (
        subprocess.run(
            ['/bin/ps', '-ww', '-p', pid, '-o', 'command='], capture_output=True, text=True
        ).stdout
        if pid
        else ''
    )
    return led, RUNNER in cmd


def done_count(led):
    return (
        sum(1 for c in led['cohorts'] if c.get('runner') and c['state'] == 'published')
        if led
        else 0
    )


if __name__ == '__main__':
    target, limit = int(sys.argv[1]), float(sys.argv[2])
    start = time.monotonic()

    base = done_count(state()[0])
    while True:
        led, alive = state()
        done = done_count(led)
        if (led and done >= base + target) or alive is False or time.monotonic() - start > limit:
            break
        time.sleep(30)
    print('runner_alive', alive, 'elapsed_s', round(time.monotonic() - start))
    print((R / 'status.json').read_text() if (R / 'status.json').exists() else 'no status')
    if led:
        print(
            'published_by_runner',
            done,
            '(+' + str(done - base) + ' since watch start)',
            'parked_sources',
            len(led['parked']),
        )
        for c in led['cohorts']:
            if c['state'] in (
                'staging',
                'staged',
                'importing',
                'imported',
                'parked',
                'publish_blocked',
            ) or (c.get('runner') and c['state'] == 'published'):
                print(
                    c['cohort'],
                    c['state'],
                    '|',
                    c['folder'],
                    '|',
                    len(c['files']),
                    c['bytes'],
                    '|',
                    (c.get('park') or {}).get('reason', ''),
                    '|',
                    json.dumps(c.get('publish', {}).get('doc_id')),
                    c.get('publish', {}).get('version'),
                )
    print('--- log events')
    print(
        '\n'.join(
            line[:420]
            for line in (R / 'runner.log').read_text().splitlines()
            if line.startswith('{')
        )[-1600:]
    )

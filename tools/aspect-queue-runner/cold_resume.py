#!/usr/bin/env python3
"""Validator-safe cold resume of one retained partial after its writer exited.

The default action validates and never writes. `--probe` adds an HTTP 206 range
proof against the recorded strong ETag. `--resume` appends only the bytes after
the retained length, under one exclusive owner lock, after that proof. It never
restarts from zero, never adopts or substitutes a writer PID and never truncates,
rewrites or deletes retained bytes.
"""

import argparse
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import pathlib
import plistlib
import re
import subprocess
import sys
import urllib.request

STRONG_ETAG = re.compile(r'"[\x21\x23-\x7e]*"')
REQUIRED = (
    'source_id',
    'volume_uuid',
    'etag',
    'total_bytes',
    'retained_bytes',
    'writer_pid',
    'partial',
)
CHUNK = 8 << 20


class Refused(Exception):
    pass


def utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def writer_alive(pid):
    """Any live process with the recorded PID refuses the resume; a recycled PID is never adopted."""
    out = subprocess.run(['/bin/ps', '-p', str(pid), '-o', 'pid='], capture_output=True, text=True)
    return bool(out.stdout.strip())


def mount_uuid(path):
    p = pathlib.Path(path).resolve()
    dev = p.stat().st_dev
    while p.parent != p and p.parent.stat().st_dev == dev:
        p = p.parent
    info = plistlib.loads(subprocess.check_output(['/usr/sbin/diskutil', 'info', '-plist', str(p)]))
    return info.get('VolumeUUID')


def prefix_sha256(path, length):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        left = length
        while left:
            b = f.read(min(CHUNK, left))
            if not b:
                break
            h.update(b)
            left -= len(b)
    return h.hexdigest()


def validate(
    sidecar,
    *,
    source_id,
    volume_uuid,
    volume_uuid_of=mount_uuid,
    alive=writer_alive,
    verify_prefix=False,
):
    """Read-only checks that a retained partial may be resumed. Returns the resume plan."""
    sidecar = pathlib.Path(sidecar)
    try:
        sc = json.loads(sidecar.read_text())
    except (OSError, ValueError):
        raise Refused('validator sidecar unreadable')
    missing = [k for k in REQUIRED if k not in sc]
    if missing:
        raise Refused('validator sidecar missing ' + ', '.join(missing))
    if sc['source_id'] != source_id:
        raise Refused('source UUID differs from the validator')
    partial = pathlib.Path(sc['partial'])
    if not partial.is_absolute() or partial.is_symlink() or not partial.is_file():
        raise Refused('retained partial is missing or not a regular file')
    if sidecar.parent != partial.parent:
        raise Refused('validator is not beside its retained partial')
    if sc['volume_uuid'] != volume_uuid or volume_uuid_of(partial) != volume_uuid:
        raise Refused('device differs from the validator')
    etag = sc['etag']
    if not isinstance(etag, str) or not STRONG_ETAG.fullmatch(etag):
        raise Refused('validator ETag is not a strong ETag')
    total, kept = sc['total_bytes'], sc['retained_bytes']
    if type(total) is not int or type(kept) is not int or not 0 < kept < total:
        raise Refused('retained length is not a resumable prefix')
    st = partial.stat()
    if st.st_size != kept:
        raise Refused('retained partial length differs from the validator')
    for key, value in (('inode', st.st_ino), ('device', st.st_dev)):
        if key in sc and sc[key] != value:
            raise Refused(key + ' differs from the validator')
    pid = sc['writer_pid']
    if type(pid) is not int or pid <= 0:
        raise Refused('validator has no writer PID')
    if alive(pid):
        raise Refused('recorded writer process is still present; not adopted')
    if verify_prefix:
        if not isinstance(sc.get('retained_sha256'), str):
            raise Refused('validator has no retained SHA-256')
        if prefix_sha256(partial, kept) != sc['retained_sha256']:
            raise Refused('retained bytes differ from the validator SHA-256')
    return {
        'source_id': source_id,
        'partial': str(partial),
        'sidecar': str(sidecar),
        'etag': etag,
        'total': total,
        'offset': kept,
        'volume_uuid': volume_uuid,
        'writer_pid': pid,
    }


def range_proof(resp, plan, end):
    headers = {k.lower(): v for k, v in resp.headers.items()}
    expected = f'bytes {plan["offset"]}-{end}/{plan["total"]}'
    if resp.status != 206:
        raise Refused(f'range request returned HTTP {resp.status}, not 206; nothing written')
    if headers.get('content-range') != expected:
        raise Refused('Content-Range differs from the retained offset; nothing written')
    if headers.get('etag') != plan['etag']:
        raise Refused('server ETag differs from the validator; nothing written')
    return {'status': 206, 'content_range': expected, 'etag': plan['etag']}


@contextlib.contextmanager
def owner_lock(plan):
    fd = os.open(plan['partial'] + '.resume-owner.lock', os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused('another resume owner holds the lock')
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps({'pid': os.getpid(), 'at': utc()}).encode())
        yield
    finally:
        os.close(fd)


def probe(plan, fetch):
    resp = fetch(plan['offset'], plan['offset'], plan['etag'])
    try:
        return range_proof(resp, plan, plan['offset'])
    finally:
        resp.close()


def record(plan, size, proof):
    sidecar = pathlib.Path(plan['sidecar'])
    sc = json.loads(sidecar.read_text())
    sc['retained_bytes'] = size
    if 'retained_sha256' in sc:
        sc['retained_sha256'] = prefix_sha256(plan['partial'], size)
    sc.setdefault('resumes', []).append(
        {'pid': os.getpid(), 'at': utc(), 'from': plan['offset'], 'to': size, 'proof': proof}
    )
    tmp = sidecar.with_name(sidecar.name + '.tmp')
    tmp.write_text(json.dumps(sc, indent=1) + '\n')
    os.replace(tmp, sidecar)


def resume(plan, fetch, revalidate, expected_sha256=None):
    """Append the remaining bytes once. Returns the outcome; raises Refused before any write."""
    with owner_lock(plan):
        if revalidate() != plan:
            raise Refused('validator changed before the owner lock was taken')
        end = plan['total'] - 1
        resp = fetch(plan['offset'], end, plan['etag'])
        try:
            proof = range_proof(resp, plan, end)
            partial = pathlib.Path(plan['partial'])
            with open(partial, 'ab') as out:
                if out.tell() != plan['offset']:
                    raise Refused('retained partial changed under the owner lock')
                try:
                    while True:
                        block = resp.read(CHUNK)
                        if not block:
                            break
                        if out.tell() + len(block) > plan['total']:
                            raise Refused('server sent more than the validator total')
                        out.write(block)
                finally:
                    out.flush()
                    os.fsync(out.fileno())
                    size = out.tell()
                    if size != plan['offset']:
                        record(plan, size, proof)
        finally:
            resp.close()
        outcome = {'source_id': plan['source_id'], 'from': plan['offset'], 'to': size}
        outcome['complete'] = size == plan['total']
        if outcome['complete'] and expected_sha256:
            outcome['sha256_match'] = prefix_sha256(partial, size) == expected_sha256
            if not outcome['sha256_match']:
                raise Refused('completed file differs from the expected SHA-256; retained as is')
        return outcome


def url_fetch(url_file):
    def fetch(start, end, etag):
        url = pathlib.Path(url_file).read_text().strip()
        req = urllib.request.Request(
            url, headers={'Range': f'bytes={start}-{end}', 'If-Range': etag}
        )
        return urllib.request.urlopen(req, timeout=120)

    return fetch


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--sidecar', required=True)
    ap.add_argument('--source-id', required=True)
    ap.add_argument('--volume-uuid', required=True)
    ap.add_argument('--url-file', help='private file holding the current signed download URL')
    ap.add_argument('--verify-prefix', action='store_true')
    ap.add_argument('--probe', action='store_true')
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--expected-sha256')
    a = ap.parse_args(argv)

    def check():
        return validate(
            a.sidecar,
            source_id=a.source_id,
            volume_uuid=a.volume_uuid,
            verify_prefix=a.verify_prefix,
        )

    try:
        plan = check()
        out = {'validated': {k: plan[k] for k in ('source_id', 'offset', 'total')}}
        if a.probe or a.resume:
            if not a.url_file:
                raise Refused('a probe or resume needs --url-file')
            out['range_proof'] = probe(plan, url_fetch(a.url_file))
        if a.resume:
            out['resume'] = resume(plan, url_fetch(a.url_file), check, a.expected_sha256)
    except Refused as e:
        print(json.dumps({'refused': str(e)}))
        return 2
    print(json.dumps(out))
    return 0


if __name__ == '__main__':
    sys.exit(main())

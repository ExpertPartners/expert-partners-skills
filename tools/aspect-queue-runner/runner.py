#!/usr/bin/env python3
"""Single-lane durable queue runner for the retained Frame.io census.

Resumes from ledger.json after any restart. A source that already has a native
mapping, a UUID directory or a same-basename file in the preservation tree is never
staged or uploaded again. Per-source exceptions are parked with a reason.
"""

import datetime
import fcntl
import hashlib
import json
import os
import pathlib
import plistlib
import re
import signal
import subprocess
import tempfile
import time
import unicodedata
from zipfile import ZIP_DEFLATED, ZipFile

import frameio_layout
from queue_settings import CONFIG as cfg_data, T, R, PY, absolute, required, component, positive

SPACE = component(cfg_data, 'space')
TASK_PATH = 'tasks/' + component(cfg_data, 'task')
DOCS = absolute(cfg_data['spaces_root']) / SPACE / 'docs' / TASK_PATH
RECORD = TASK_PATH + '/' + component(cfg_data, 'record')
SENTINEL = '<!-- aspect-queue-runner:latest -->'
WORKER = absolute(cfg_data['worker'])
WORKER_VOLUME = str(absolute(cfg_data['worker_volume']))
WORKER_LABEL = required(cfg_data, 'worker_label')
ASPECT = str(absolute(cfg_data['aspect']))
DROID = str(absolute(cfg_data['droid']))
VOLUME = absolute(cfg_data['volume'])
VOL_UUID = required(cfg_data, 'volume_uuid')
BASE = VOLUME / required(cfg_data, 'base')
ROOT = BASE / required(cfg_data, 'root')
if (
    not BASE.is_relative_to(VOLUME)
    or not ROOT.is_relative_to(BASE)
    or '..' in ROOT.parts
    or BASE == VOLUME
    or ROOT == BASE
):
    raise ValueError('Invalid preservation path')
LAYOUT = cfg_data.get('frameio_layout')
if LAYOUT is not None:
    LAYOUT_ROOT = BASE / required(LAYOUT, 'root')
    LAYOUT_PROJECTS = LAYOUT.get('projects')
    if (
        '..' in LAYOUT_ROOT.parts
        or not LAYOUT_ROOT.is_relative_to(BASE)
        or LAYOUT_ROOT == BASE
        or LAYOUT_ROOT.is_relative_to(ROOT)
        or ROOT.is_relative_to(LAYOUT_ROOT)
        or not isinstance(LAYOUT_PROJECTS, dict)
        or not LAYOUT_PROJECTS
        or not all(k and isinstance(v, str) and v for k, v in LAYOUT_PROJECTS.items())
    ):
        raise ValueError('Invalid Frame.io layout configuration')
    try:
        for v in LAYOUT_PROJECTS.values():
            frameio_layout.component(v, 'Frame.io project name')
    except frameio_layout.LayoutRefused as e:
        raise ValueError('Invalid Frame.io layout configuration') from e
PRIMARY = required(cfg_data, 'primary_team')
SECONDARY = required(cfg_data, 'secondary_team')
TEAM_NAME = {
    PRIMARY: required(cfg_data, 'primary_name'),
    SECONDARY: required(cfg_data, 'secondary_name'),
}
HELD = cfg_data['held']
if (
    len(TEAM_NAME) != 2
    or not isinstance(HELD, dict)
    or len(HELD) < 4
    or not all(k and required(HELD, k) for k in HELD)
):
    raise ValueError('Missing team or source holds')
HELD_FOLDER = required(cfg_data, 'held_folder')
HELD_REASON = required(cfg_data, 'held_reason')
CENSUS_LOG = absolute(cfg_data['census_log'])
CENSUS_MARKER = required(cfg_data, 'census_marker')
SCREEN = absolute(cfg_data['screen'])
MAPPING_PREFIX = component(cfg_data, 'mapping_prefix')
SCOPE_PREFIX = component(cfg_data, 'scope_prefix')
RECEIPT_PREFIX = component(cfg_data, 'receipt_prefix')
COURSE_PREFIX = required(cfg_data, 'course_prefix')
COURSE_BASIS = required(cfg_data, 'course_basis')
EVENT_PREFIX = required(cfg_data, 'event_prefix')
PRIORITY = cfg_data['priority']
if (
    not isinstance(PRIORITY, list)
    or not PRIORITY
    or not all(isinstance(x, str) and x for x in PRIORITY)
):
    raise ValueError('Missing priority folders')
WORKER_SHA = 'a94840e628a7aa7adbfbc85ecebf0974e0e60fe6a8323317eb49eaa04dcc5ddf'
TERMINAL = ('published', 'parked', 'publish_blocked')
MAX_FILES, MAX_BYTES = 12, 40_000_000_000
LEDGER = {}
CHILD = []


def utc():
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .isoformat(timespec='seconds')
        .replace('+00:00', 'Z')
    )


def sha(b):
    return hashlib.sha256(b).hexdigest()


def log(event, **kw):
    with open(R / 'runner.log', 'a') as f:
        f.write(
            json.dumps(
                {'event': event, 'utc': utc(), 'pid': os.getpid(), **kw},
                ensure_ascii=False,
                default=str,
            )
            + '\n'
        )
        f.flush()


def write_status(phase, c=None):
    s = {
        'runner_pid': os.getpid(),
        'updated': utc(),
        'phase': phase,
        'current_cohort': c['cohort'] if c else None,
        'current_state': c['state'] if c else None,
        'current_folder': c['folder'] if c else None,
        'totals': LEDGER['totals'],
        'states': {
            k: sum(1 for x in LEDGER['cohorts'] if x['state'] == k)
            for k in (
                'pending',
                'staging',
                'staged',
                'importing',
                'imported',
                'published',
                'parked',
                'publish_blocked',
            )
        },
        'parked_sources': len(LEDGER['parked']),
    }
    tmp = R / 'status.tmp'
    tmp.write_text(json.dumps(s, ensure_ascii=False))
    os.replace(tmp, R / 'status.json')


def save(phase=None, c=None):
    tmp = R / 'ledger.tmp'
    b = (json.dumps(LEDGER, ensure_ascii=False, indent=1) + '\n').encode()
    tmp.write_bytes(b)
    with open(tmp, 'rb+') as f:
        os.fsync(f.fileno())
    os.replace(tmp, R / 'ledger.json')
    write_status(phase or 'ledger_saved', c)


def census():
    line = next(s for s in CENSUS_LOG.read_text().splitlines() if CENSUS_MARKER in s)
    return {x['id']: x for x in json.loads(json.loads(line[line.index('{') :])['content'])['files']}


def receipt_rows():
    """Distinct source UUIDs across every published receipt; older cumulative archives overlap later ones."""
    rows, seen = [], {}
    for f in sorted(DOCS.glob('*.zip')):
        try:
            with ZipFile(f) as z:
                for nm in z.namelist():
                    if nm == 'exact-mapping.json' or (
                        nm.startswith(
                            (
                                'frameio/mappings/',
                                'immutable-11/frameio-imports-11.json',
                                'mappings/',
                                'native/',
                            )
                        )
                        and nm.endswith('.json')
                        and not nm.endswith('-readback.json')
                    ):
                        a = json.loads(z.read(nm))
                        if isinstance(a, list):
                            for r in a:
                                if (
                                    isinstance(r, dict)
                                    and r.get('source_id')
                                    and r.get('aspect_id')
                                ):
                                    old = seen.get(r['source_id'])
                                    if old is None:
                                        seen[r['source_id']] = r
                                        rows.append(r)
                                    else:
                                        assert (old['aspect_id'], old['bytes']) == (
                                            r['aspect_id'],
                                            r['bytes'],
                                        ), 'conflicting receipt rows for one source'
        except AssertionError:
            raise
        except Exception as e:
            raise SystemExit(f'receipt unreadable: {f.name}: {type(e).__name__}')
    return rows


def scratch_rows():
    rows = []
    for f in sorted(T.glob(MAPPING_PREFIX + '*/exact-mapping.json')):
        rows += [
            r for r in json.loads(f.read_bytes()) if isinstance(r, dict) and r.get('source_id')
        ]
    return rows


def precedents():
    parent, proj = {}, {}
    for r in receipt_rows() + scratch_rows():
        if r.get('team_id'):
            parent.setdefault(r.get('parent_id'), set()).add(r['team_id'])
            proj.setdefault(r.get('project_id'), set()).add(r['team_id'])
    return parent, proj


def volume_ok():
    try:
        return (
            VOLUME.is_mount()
            and BASE.is_dir()
            and not BASE.is_symlink()
            and BASE.stat().st_dev == VOLUME.stat().st_dev
            and plistlib.loads(
                subprocess.check_output(['/usr/sbin/diskutil', 'info', '-plist', str(VOLUME)])
            )['VolumeUUID']
            == VOL_UUID
        )
    except Exception:
        return False


def wait_for_volume():
    deadline = time.monotonic() + 6 * 3600
    while not volume_ok():
        log('waiting_for_volume')
        write_status('waiting_for_volume')
        if time.monotonic() > deadline:
            raise SystemExit('preservation volume unavailable for six hours')
        time.sleep(60)


def preservation_state():
    uuids, names = set(), set()
    for dp, dn, fn in os.walk(BASE):
        uuids.update(dn)
        names.update(fn)
    return uuids, names


def read_events(path):
    out = []
    p = pathlib.Path(path)
    if p.exists():
        for line in p.read_text(errors='replace').splitlines():
            if line.startswith('{'):
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def cohort_dir(c):
    d = R / 'cohorts' / c['cohort']
    d.mkdir(parents=True, exist_ok=True)
    return d


def norm(n):
    return unicodedata.normalize('NFC', n).casefold().rstrip()


def pattern(p):
    stems = {norm(p.stem), norm(p.stem.translate(str.maketrans({':': '_', '?': '_', '"': '_'})))}
    return re.compile(
        '(?:'
        + '|'.join(re.escape(s) for s in sorted(stems))
        + r')(?: \(\d+\))?'
        + re.escape(norm(p.suffix))
    )


def listing(spec, team):
    base = 'aspect://~/' + team
    lines = subprocess.check_output([ASPECT, 'ls', base], text=True).splitlines()
    names = {n for n in lines if any(rx.fullmatch(norm(n)) for _, _, rx in spec)}
    return {
        v['id']: v
        for n in names
        for v in json.loads(
            subprocess.check_output([ASPECT, 'ls', base + '/' + n, '--json'], text=True)
        )
        if v['type'] == 'asset'
    }


def alive(pid, script):
    try:
        cmd = subprocess.check_output(
            ['/bin/ps', '-ww', '-p', str(pid), '-o', 'command='], text=True
        )
    except subprocess.CalledProcessError:
        return False
    return Path_name(script) in cmd


def Path_name(p):
    return p.name


def park(c, reason, evidence=None):
    c['state'] = 'parked'
    c['park'] = {'at': utc(), 'reason': reason, 'evidence': evidence or []}
    log('cohort_parked', cohort=c['cohort'], reason=reason)
    save('parked', c)


def park_source(c, f, reason):
    c['files'] = [x for x in c['files'] if x['id'] != f['id']]
    c['bytes'] -= f['bytes']
    LEDGER['parked'].append(
        {
            'source_id': f['id'],
            'name': f['name'],
            'bytes': f['bytes'],
            'folder': c['folder'],
            'cohort': c['cohort'],
            'reason': reason,
            'at': utc(),
        }
    )
    log('source_parked', cohort=c['cohort'], source_id=f['id'], reason=reason)


def pin(c):
    wait_for_volume()
    cen = census()
    uuids, names = preservation_state()
    mapped = {r['source_id'] for r in receipt_rows() + scratch_rows()}
    wb = WORKER.read_bytes()
    assert sha(wb) == WORKER_SHA
    for f in list(c['files']):
        x = cen.get(f['id'])
        reason = None
        if (
            not x
            or (
                x.get('parent_id'),
                x.get('project_id'),
                x.get('file_size'),
                x.get('name'),
                x.get('folder_path'),
            )
            != (f['parent'], f['project'], f['bytes'], f['name'], c['folder'])
            or not str(x.get('media_type', '')).startswith('video')
        ):
            reason = 'retained census row no longer matches its pinned identity'
        elif f['id'] in uuids:
            reason = 'source UUID already owns a directory in the preservation tree; untouched'
        elif f['name'] in names or f['name'] + '.partial' in names:
            reason = 'same basename already exists in the preservation tree; untouched under the same-basename guard'
        elif f['id'] in mapped:
            reason = 'source already has a native mapping; not replayed'
        if reason:
            park_source(c, f, reason)
    if not c['files']:
        park(c, 'no eligible sources left in cohort')
        return
    sc = [[f['id'], f['name'], f['bytes'], f['project'], f['parent']] for f in c['files']]
    sc.sort(key=lambda r: r[2])
    sp = (
        pathlib.Path(tempfile.mkdtemp(dir=T, prefix=SCOPE_PREFIX + c['cohort'] + '-'))
        / 'scope.json'
    )
    sp.write_text(json.dumps(sc, ensure_ascii=False))
    c['scope'] = {'path': str(sp), 'sha256': sha(sp.read_bytes())}
    c['state'] = 'staging'
    c['stage'] = {'attempts': 0}
    log(
        'cohort_pinned',
        cohort=c['cohort'],
        files=len(c['files']),
        bytes=c['bytes'],
        scope=c['scope'],
    )
    save('pinned', c)


def staged_original(f):
    """The one staged file in the source's UUID directory, by its on-disk name."""
    d = ROOT / f['id']
    # A missing or unreadable directory raises OSError, which the caller retries.
    files = [p for p in d.iterdir() if not p.name.startswith('.')]
    if len(files) != 1 or files[0].is_symlink() or not files[0].is_file():
        raise frameio_layout.LayoutRefused('expected exactly one staged original')
    if files[0].stat().st_size != f['bytes']:
        raise frameio_layout.LayoutRefused('staged original size differs from the pinned size')
    return files[0]


def lay_out():
    """Place verified staged originals of the configured projects in the Frame.io layout.

    Runs on every loop pass and is idempotent. A refusal is recorded once per source
    and never parks the cohort, blocks an import or changes the staged original.
    """
    if LAYOUT is None or not volume_ok():
        return
    done = LEDGER.setdefault('layout', {})
    changed = False
    for c in LEDGER['cohorts']:
        if c['state'] not in ('staged', 'importing', 'imported', 'published', 'publish_blocked'):
            continue
        for f in c['files']:
            name = LAYOUT_PROJECTS.get(f.get('project'))
            if name is None or f['id'] in done:
                continue
            rec = {'cohort': c['cohort'], 'at': utc()}
            try:
                staged = staged_original(f)
                rel, hidden = frameio_layout.relative_path(
                    name, c['folder'], f['name'], staged.name
                )
                rec.update(
                    state=frameio_layout.place(LAYOUT_ROOT, rel, staged),
                    path=str(rel),
                    original_basename=staged.name,
                    hidden_extension=hidden,
                )
            except frameio_layout.LayoutRefused as e:
                rec.update(state='refused', reason=str(e)[:300])
            except OSError as e:
                # A volume or permission problem is transient; retry on the next pass.
                log('layout_deferred', source_id=f['id'], error_type=type(e).__name__)
                continue
            done[f['id']] = rec
            log('layout_' + rec['state'], source_id=f['id'], cohort=c['cohort'])
            changed = True
    if changed:
        save('layout')


def build_cfg(c):
    cfg = WORKER.read_bytes().decode().replace(WORKER_VOLUME, str(VOLUME)).splitlines()
    for key, value in (
        ('entries=', [[f['id'], f['name'], f['bytes']] for f in c['files']]),
        ('origin=', {f['id']: [f['project'], f['parent']] for f in c['files']}),
    ):
        (k,) = [i for i, line in enumerate(cfg) if line.startswith(key)]
        cfg[k] = key + repr(value)
    return (
        '\n'.join(line.replace(WORKER_LABEL, c['cohort'] + ' company originals') for line in cfg)
        + '\n'
    )


def stage(c):
    d = cohort_dir(c)
    script, out, err = d / 'stage.py', d / 'stage.out', d / 'stage.err'
    st = c.setdefault('stage', {})
    ev = read_events(out)
    if ev and ev[-1].get('event') == 'batch_complete':
        finish_stage(c, ev, out)
        return
    pid = st.get('pid')
    p = CHILD[0] if CHILD else None
    if pid and (p is not None or alive(pid, script)):
        pass
    else:
        started = any(e.get('event') == 'start' for e in ev)
        if ev and ev[-1].get('event') == 'blocked':
            park(
                c,
                'source worker blocked: ' + str(ev[-1].get('reason'))[:300],
                [{'error_type': ev[-1].get('error_type')}],
            )
            return
        if started:
            park(
                c,
                'staging interrupted after a transfer start; retained partial is not resumed (cold-resume route unavailable)',
                [{'stage_log': str(out)}],
            )
            return
        if st.get('attempts', 0) >= 3:
            park(
                c,
                'source confirmation failed three times before any transfer start',
                [{'stage_log': str(out)}],
            )
            return
        if st.get('attempts'):
            time.sleep(600)
        script.write_text(build_cfg(c))
        env = {k: v for k, v in os.environ.items() if k != 'ASPECT_STALLED_PID'}
        st['attempts'] = st.get('attempts', 0) + 1
        st['log'] = str(out)
        p = subprocess.Popen(
            [PY, '-u', str(script)],
            stdout=open(out, 'w'),
            stderr=open(err, 'a'),
            stdin=subprocess.DEVNULL,
            env=env,
        )
        CHILD[:] = [p]
        st['pid'] = p.pid
        st['started'] = utc()
        log(
            'stage_started',
            cohort=c['cohort'],
            pid=p.pid,
            attempt=st['attempts'],
            files=len(c['files']),
            bytes=c['bytes'],
        )
        save('staging', c)
    while True:
        ev = read_events(out)
        write_status('staging', c)
        rc = p.poll() if p is not None else (0 if not alive(pid, script) else None)
        if rc is not None:
            break
        time.sleep(20)
    st['exit'] = rc
    ev = read_events(out)
    if ev and ev[-1].get('event') == 'batch_complete':
        finish_stage(c, ev, out)
    elif ev and ev[-1].get('event') == 'blocked':
        park(
            c,
            'source worker blocked: ' + str(ev[-1].get('reason'))[:300],
            [{'error_type': ev[-1].get('error_type'), 'exit': rc}],
        )
    else:
        park(
            c,
            f'source worker exited {rc} without a terminal event; staged bytes are not resumed',
            [{'stage_log': str(out)}],
        )


def finish_stage(c, ev, out):
    rows = [r for r in ev if r.get('event') == 'verified']
    last = ev[-1]
    if (
        {r['asset_id'] for r in rows} != {f['id'] for f in c['files']}
        or len(rows) != len(c['files'])
        or last.get('files') != len(c['files'])
        or last.get('bytes') != c['bytes']
        or sum(r['bytes'] for r in rows) != c['bytes']
    ):
        park(c, 'stage terminal does not match the pinned cohort scope', [{'stage_log': str(out)}])
        return
    first = next((e for e in ev if e.get('event') == 'source_confirmed'), None)
    secs = None
    if first and first.get('utc') and last.get('utc'):
        secs = (
            datetime.datetime.fromisoformat(last['utc'].replace('Z', '+00:00'))
            - datetime.datetime.fromisoformat(first['utc'].replace('Z', '+00:00'))
        ).total_seconds()
    c['state'] = 'staged'
    c['stage'].update({'log': str(out), 'finished': utc(), 'seconds': secs})
    log('stage_complete', cohort=c['cohort'], files=len(c['files']), bytes=c['bytes'], seconds=secs)
    save('staged', c)


def import_(c):
    # Legacy ledgers have no per-file routing. New plans must agree before any side effects.
    files = c.get('files', [])
    if c.get('routing_version') or any('team' in f for f in files):
        if not files or not c.get('team') or any(f.get('team') != c['team'] for f in files):
            raise ValueError('file team does not match cohort team')
    d = cohort_dir(c)
    imp = c.setdefault('import', {})
    if imp.get('mapping'):
        c['state'] = 'imported'
        save('imported', c)
        return
    hits = sorted(T.glob(MAPPING_PREFIX + c['cohort'] + '-*/exact-mapping.json'))
    if hits:
        b = pathlib.Path(hits[0]).read_bytes()
        imp['mapping'] = {'path': str(hits[0]), 'sha256': sha(b), 'bytes': len(b)}
        c['state'] = 'imported'
        save('imported', c)
        return
    ev = read_events(c['stage']['log'])
    rows = [r for r in ev if r.get('event') == 'verified']
    byid = {f['id']: f for f in c['files']}
    spec = []
    for r in rows:
        f = byid[r['asset_id']]
        p = ROOT / f['id'] / f['name']
        if not (
            p.parent == ROOT / f['id']
            and p.name == f['name']
            and f['bytes'] == r['bytes']
            and p.stat().st_size == f['bytes']
            and not p.is_symlink()
            and r.get('source_range_and_etag')
            and r.get('full_audio_video_decode')
        ):
            park(
                c,
                'staged file or verification flags differ from the stage record',
                [{'source_id': f['id']}],
            )
            return
        spec.append((r, p, pattern(p)))
    base = 'aspect://~/' + c['team']
    pre = d / 'pre-import.json'
    if not pre.exists():
        pre.write_text(json.dumps({'known': sorted(listing(spec, c['team'])), 'at': utc()}))
    known = set(json.loads(pre.read_text())['known'])
    was_importing = c['state'] == 'importing'
    if not was_importing:
        c['state'] = 'importing'
        imp['started'] = utc()
        save('importing', c)
    clock = time.monotonic()
    up = d / 'upload-result.json'
    rc, result = None, None
    has_result = up.exists()
    interrupted = was_importing and not has_result
    if interrupted:
        # A missing response does not prove the previous transfer failed.
        log(
            'native_interrupted_reconcile_only',
            cohort=c['cohort'],
            interrupted_at=utc(),
            started=imp.get('started'),
        )
    elif not has_result:
        log(
            'native_start',
            cohort=c['cohort'],
            files=len(c['files']),
            bytes=c['bytes'],
            before_target_ids=sorted(known),
        )
        with open(d / 'upload.stdout', 'w') as o, open(d / 'upload.stderr', 'w') as e:
            p = subprocess.Popen(
                [ASPECT, 'upload', *[str(x[1]) for x in spec], base, '--keep-both', '--json'],
                stdout=o,
                stderr=e,
                stdin=subprocess.DEVNULL,
            )
            CHILD[:] = [p]
            while p.poll() is None:
                write_status('native_upload', c)
                time.sleep(15)
            CHILD.clear()
            rc = p.returncode
        try:
            result = json.loads((d / 'upload.stdout').read_text())
        except ValueError:
            result = None
        up.write_text(
            json.dumps(
                {
                    'exit': rc,
                    'result': result,
                    'stderr_tail': (d / 'upload.stderr').read_text(errors='replace')[-600:],
                }
            )
        )
    else:
        log('native_resume_without_upload', cohort=c['cohort'])
        rc, result = (
            json.loads(up.read_text()).get('exit'),
            json.loads(up.read_text()).get('result'),
        )
    fresh = {i: x for i, x in listing(spec, c['team']).items() if i not in known}
    mapping, used, unresolved = [], set(), []
    for r, p, rx in spec:
        f = byid[r['asset_id']]
        m = [
            a
            for a in fresh.values()
            if a['size'] == f['bytes'] and rx.fullmatch(norm(a['name'])) and a['id'] not in used
        ]
        if len(m) != 1:
            unresolved.append({'source_id': f['id'], 'candidates': [a['id'] for a in m]})
            continue
        a = m[0]
        used.add(a['id'])
        mapping.append(
            dict(
                source_id=f['id'],
                project_id=f['project'],
                parent_id=f['parent'],
                source_display_name=f['name'],
                original_basename=p.name,
                bytes=f['bytes'],
                local_sha256=r['local_sha256'],
                team_id=c['team'],
                aspect_id=a['id'],
                aspect_name=a['name'],
            )
        )
    complete = not unresolved and len(mapping) == len(spec)
    if interrupted:
        resolved = {row['source_id'] for row in mapping}
        complete = complete and len(mapping) == len(c['files']) and resolved == set(byid)
    pinned = None
    if mapping and (not interrupted or complete):
        fp = (
            pathlib.Path(tempfile.mkdtemp(dir=T, prefix=MAPPING_PREFIX + c['cohort'] + '-'))
            / 'exact-mapping.json'
        )
        b = (json.dumps(mapping, ensure_ascii=False, separators=(',', ':')) + '\n').encode()
        with fp.open('xb') as q:
            q.write(b)
            q.flush()
            os.fsync(q.fileno())
        os.chmod(fp, 0o600)
        pinned = {'path': str(fp), 'bytes': len(b), 'sha256': sha(b)}
        imp['mapping'] = pinned
    elapsed = round(time.monotonic() - clock, 3)
    provider = (
        {'event': 'provider', 'exit': rc, 'result': result}
        if result is not None
        else {'event': 'provider_response_unreadable', 'returncode': rc}
    )
    if interrupted:
        provider = {
            'event': 'upload_result_absent',
            'result': None,
            'reconciled_by_readback': complete,
        }
    nev = [
        {
            'event': 'start',
            'source_ids': [x[0]['asset_id'] for x in spec],
            'count': len(spec),
            'bytes': c['bytes'],
            'before_target_ids': sorted(known),
        },
        provider,
    ]
    if pinned:
        nev.append(
            {
                'event': 'pinned',
                'path': pinned['path'],
                'bytes': pinned['bytes'],
                'sha256': pinned['sha256'],
                'native_count': len(mapping),
                'media_bytes': sum(q['bytes'] for q in mapping),
                'elapsed_s': elapsed,
            }
        )
    imp['log'] = str(d / 'native.out')
    with open(imp['log'], 'a' if interrupted else 'w') as out:
        out.writelines(json.dumps(x, ensure_ascii=False) + '\n' for x in nev)
    if interrupted and not complete:
        missing = len(c['files']) - len(resolved)
        park(
            c,
            'interrupted upload with no recorded result; exact native readback unresolved '
            f'for {missing} of {len(c["files"])} staged sources; nothing re-uploaded; manual reconcile required',
            unresolved,
        )
        return
    if not complete:
        park(
            c,
            f'exact native readback unresolved for {len(spec) - len(mapping)} of {len(spec)} staged source(s); nothing replayed',
            unresolved,
        )
        return
    c['state'] = 'imported'
    c['import']['finished'] = utc()
    log(
        'native_complete',
        cohort=c['cohort'],
        native=len(mapping),
        bytes=c['bytes'],
        seconds=elapsed,
        exit=rc,
        result=result,
    )
    save('imported', c)


def publish(c):
    d = cohort_dir(c)
    imp = c['import']
    b = pathlib.Path(imp['mapping']['path']).read_bytes()
    assert sha(b) == imp['mapping']['sha256'], 'mapping pin digest changed'
    m = json.loads(b)
    assert len(m) == len(c['files']) and sum(r['bytes'] for r in m) == c['bytes']
    prior = receipt_rows()
    t = LEDGER['totals']
    pn, pb = len(prior), sum(r['bytes'] for r in prior)
    assert (pn, pb) == (t['union_count'], t['union_bytes']), (
        'receipt archive differs from ledger totals',
        pn,
        pb,
        t,
    )
    for k in ('source_id', 'aspect_id'):
        assert not {r[k] for r in prior} & {r[k] for r in m}, 'mapping overlaps an existing receipt'
    sev = read_events(c['stage']['log'])
    if imp.get('log'):
        nev = read_events(imp['log'])
    else:
        # A recovered mapping can outlive the ledger commit that recorded its log.
        native = d / 'native.out'
        nev = read_events(native)
        if not nev:
            park(c, 'missing native evidence for recovered mapping; manual reconcile required')
            return
        last = nev[-1]
        if (
            last.get('event') != 'pinned'
            or last.get('path') != imp['mapping']['path']
            or last.get('bytes') != len(b)
            or imp['mapping'].get('bytes') != len(b)
            or last.get('sha256') != imp['mapping']['sha256']
        ):
            park(c, 'mismatched native evidence for recovered mapping; manual reconcile required')
            return
        imp['log'] = str(native)
    rec = dict(nev[-1]) if nev and nev[-1].get('event') == 'pinned' else {}
    rec.pop('path', None)
    native_s = rec.get('elapsed_s')
    name = c.get('receipt') or RECEIPT_PREFIX + c['cohort'] + '-native.zip'
    assert not (DOCS / name).exists(), 'receipt path already exists: ' + name
    out = pathlib.Path(tempfile.mkdtemp()) / name
    summary = dict(
        runner='aspect-queue-runner',
        cohort=c['cohort'],
        folder=c['folder'],
        team_id=c['team'],
        stage_job='runner-stage:' + c['cohort'],
        native_job='runner-native:' + c['cohort'],
        technical_floor=t['count'] + len(m),
        technical_bytes=t['bytes'] + c['bytes'],
        post_baseline_union=pn + len(m),
        post_baseline_bytes=pb + c['bytes'],
        cohort_files=len(m),
        cohort_bytes=c['bytes'],
        stage_seconds=c['stage'].get('seconds'),
        native_seconds=native_s,
    )
    with ZipFile(out, 'x', ZIP_DEFLATED) as z:
        z.writestr('exact-mapping.json', b)
        z.writestr(
            'source.json',
            json.dumps([{k: v for k, v in r.items() if k != 'destination'} for r in sev]),
        )
        z.writestr('native-readback.json', json.dumps(nev))
        z.writestr('summary.json', json.dumps(summary))
    with ZipFile(out) as z:
        assert z.testzip() is None and z.read('exact-mapping.json') == b
    c['publish'] = c.get('publish') or {'attempts': 0, 'zip': name}
    c['publish']['attempts'] += 1
    save('publishing', c)
    pr = subprocess.run(
        [DROID, 'space', 'doc', 'write', SPACE, TASK_PATH + '/' + name, '--file', str(out)],
        capture_output=True,
        text=True,
    )
    if pr.returncode != 0:
        log(
            'publish_failed',
            cohort=c['cohort'],
            attempt=c['publish']['attempts'],
            stderr=pr.stderr[-400:],
        )
        if c['publish']['attempts'] >= 3:
            c['state'] = 'publish_blocked'
            c['publish']['error'] = pr.stderr[-400:]
        save('publish_failed', c)
        time.sleep(60)
        return
    try:
        res = json.loads(pr.stdout)
    except ValueError:
        res = {}
    c['publish'].update(
        {
            'doc_id': res.get('documentId') or res.get('id'),
            'version': str(res.get('version')),
            'at': utc(),
            'sha256': sha(out.read_bytes()),
            'bytes': out.stat().st_size,
        }
    )
    t['count'] += len(m)
    t['bytes'] += c['bytes']
    t['union_count'] += len(m)
    t['union_bytes'] += c['bytes']
    c['state'] = 'published'
    log(
        'published',
        cohort=c['cohort'],
        zip=name,
        doc_id=c['publish']['doc_id'],
        version=c['publish']['version'],
        totals=t,
    )
    save('published', c)
    line = (
        f"- **{c['cohort']}** ({c['folder']}): {len(m)} originals / {c['bytes']:,} bytes staged with range and strong-ETag checks and full audio/video decode"
        f"{' in ' + str(c['stage'].get('seconds')) + ' seconds' if c['stage'].get('seconds') is not None else ''}, then imported once with keep-both into private {TEAM_NAME[c['team']]}. "
        f"Exact native readback matched {len(m)} new IDs with zero skips or failures. [Receipt](document://{TASK_PATH}/{name}). "
        f"Technical floor **{t['count']} / {t['bytes']:,} bytes**; exact post-baseline union **{t['union_count']} / {t['union_bytes']:,} bytes**. Guarded filing and every hold are unchanged.\n\n"
    )
    er = subprocess.run(
        [DROID, 'space', 'doc', 'edit', SPACE, RECORD, '--old', SENTINEL, '--new', line + SENTINEL],
        capture_output=True,
        text=True,
    )
    c['publish']['record_edit'] = 'ok' if er.returncode == 0 else 'failed: ' + er.stderr[-300:]
    save('published', c)


def slug(s):
    s = re.sub(
        r'[^a-z0-9]+',
        '-',
        unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower(),
    ).strip('-')
    return s[:44] or 'folder'


def build_plan():
    d = json.loads(SCREEN.read_bytes())
    rows = [r for r in d['rows'] if r['cls'] == 'remaining' and r['media'].startswith('video')]
    mapped = {r['source_id'] for r in receipt_rows() + scratch_rows()}
    parent_team, proj_team = precedents()
    parked, eligible = [], []
    seen_ids = set()
    for r in rows:
        f = r['folder']
        if r['id'] in mapped:
            continue
        p = {'source_id': r['id'], 'name': r['name'], 'bytes': r['bytes'], 'folder': f, 'at': utc()}
        if r['id'] in seen_ids:
            parked.append(dict(p, reason='repeated source UUID; first row retained', cohort=None))
            continue
        seen_ids.add(r['id'])
        if r['bytes'] == 0:
            parked.append(dict(p, reason='zero-byte source row; nothing to stage', cohort=None))
        elif r['id'] in HELD:
            parked.append(dict(p, reason=HELD[r['id']] + '; existing hold preserved', cohort=None))
        elif HELD_FOLDER in f:
            parked.append(dict(p, reason=HELD_REASON, cohort=None))
        else:
            parents = parent_team.get(r['parent'], set())
            projects = proj_team.get(r['project'], set())
            if len(parents) == 1 and len(projects) == 1 and parents != projects:
                parked.append(
                    dict(p, reason='parent and project team precedents conflict', cohort=None)
                )
                continue
            if len(parents) == 1:
                team, basis, rule = next(iter(parents)), 'parent receipt precedent', 'parent'
            elif f.startswith(COURSE_PREFIX):
                team, basis, rule = PRIMARY, COURSE_BASIS, 'folder'
            elif parents:
                parked.append(dict(p, reason='ambiguous parent team precedent', cohort=None))
                continue
            elif len(projects) == 1:
                team, basis, rule = next(iter(projects)), 'project receipt precedent', 'project'
            else:
                parked.append(
                    dict(p, reason='destination team has no unique custody precedent', cohort=None)
                )
                continue
            if team not in (PRIMARY, SECONDARY):
                parked.append(dict(p, reason='unrecognized destination team', cohort=None))
                continue
            eligible.append((r, team, basis, rule))

    def rank(item):
        f = item[0]['folder']
        if f in PRIORITY:
            return (0, PRIORITY.index(f), '')
        if f.startswith(COURSE_PREFIX):
            return (1, 0, f)
        if f.startswith(EVENT_PREFIX):
            return (2, 0, f)
        return (3, 0, f)

    eligible.sort(key=rank)
    cohorts, used = [], set()
    groups = {}
    for r, team, basis, rule in eligible:
        groups.setdefault(r['folder'], {}).setdefault(team, []).append((r, basis, rule))
    for folder, teams in groups.items():
        s = slug(folder.split('/')[-1])
        base_slug = s if s not in used else s + '-' + sha(folder.encode())[:4]
        used.add(base_slug)
        n = 0
        for team in (PRIMARY, SECONDARY):
            seen = set()
            chunks = []
            size = 0
            for r, basis, rule in sorted(teams.get(team, []), key=lambda e: e[0]['bytes']):
                key = (r['name'], r['bytes'])
                if key in seen:
                    parked.append(
                        {
                            'source_id': r['id'],
                            'name': r['name'],
                            'bytes': r['bytes'],
                            'folder': folder,
                            'team': team,
                            'at': utc(),
                            'reason': 'same name and byte size in the same folder and team; native identity would be ambiguous',
                            'cohort': None,
                        }
                    )
                    continue
                seen.add(key)
                if not chunks or len(chunks[-1]) >= MAX_FILES or size + r['bytes'] > MAX_BYTES:
                    chunks.append([])
                    size = 0
                chunks[-1].append(
                    {
                        'id': r['id'],
                        'name': r['name'],
                        'bytes': r['bytes'],
                        'project': r['project'],
                        'parent': r['parent'],
                        'team': team,
                        'team_basis': basis,
                        'team_rule': rule,
                    }
                )
                size += r['bytes']
            for files in chunks:
                assert all(f['team'] == team for f in files), 'mixed-team cohort'
                n += 1
                cohorts.append(
                    {
                        'cohort': f'{base_slug}{n:02d}',
                        'folder': folder,
                        'team': team,
                        'team_basis': '; '.join(dict.fromkeys(f['team_basis'] for f in files)),
                        'routing_version': 1,
                        'files': files,
                        'bytes': sum(f['bytes'] for f in files),
                        'state': 'pending',
                        'runner': True,
                    }
                )
    return cohorts, parked


def init_ledger():
    rows = receipt_rows()
    n, b = len(rows), sum(r['bytes'] for r in rows)
    baseline = cfg_data['baseline']
    assert (n, b) == (positive(baseline, 'count'), positive(baseline, 'bytes')), (
        'unexpected receipt baseline',
        n,
        b,
    )
    first = cfg_data['published']
    second = cfg_data['imported']
    first_mapping = absolute(first['mapping'])
    scope = absolute(second['scope'])
    m1 = json.loads(first_mapping.read_bytes())
    c1 = {
        'cohort': component(first, 'cohort'),
        'folder': required(first, 'folder'),
        'team': PRIMARY,
        'state': 'published',
        'bytes': positive(first, 'bytes'),
        'files': [
            {
                'id': r['source_id'],
                'name': r['source_display_name'],
                'bytes': r['bytes'],
                'project': r['project_id'],
                'parent': r['parent_id'],
            }
            for r in m1
        ],
        'import': {
            'mapping': {'path': str(first_mapping), 'sha256': sha(first_mapping.read_bytes())}
        },
        'stage': {'log': str(absolute(first['stage_log']))},
        'publish': {
            'zip': component(first, 'receipt'),
            'doc_id': required(first, 'doc_id'),
            'version': required(first, 'version'),
            'attempts': 1,
            'seeded': utc(),
        },
    }
    mp = absolute(second['mapping'])
    m2 = json.loads(mp.read_bytes())
    c2 = {
        'cohort': component(second, 'cohort'),
        'folder': required(second, 'folder'),
        'team': PRIMARY,
        'state': 'imported',
        'bytes': positive(second, 'bytes'),
        'runner': True,
        'seeded': utc(),
        'files': [
            {
                'id': r['source_id'],
                'name': r['source_display_name'],
                'bytes': r['bytes'],
                'project': r['project_id'],
                'parent': r['parent_id'],
            }
            for r in m2
        ],
        'scope': {'path': str(scope), 'sha256': sha(scope.read_bytes())},
        'stage': {'log': str(absolute(second['stage_log'])), 'seconds': None},
        'import': {
            'mapping': {
                'path': str(mp),
                'sha256': sha(mp.read_bytes()),
                'bytes': mp.stat().st_size,
            },
            'log': str(absolute(second['import_log'])),
        },
        'receipt': component(second, 'receipt'),
    }
    cohorts, parked = build_plan()
    return {
        'version': 1,
        'created': utc(),
        'runs': [],
        'filed_checkpoint': {
            k: positive(cfg_data['checkpoint'], k) for k in ('count', 'bytes', 'brief_version')
        },
        'totals': {
            'count': positive(cfg_data['totals'], 'count'),
            'bytes': positive(cfg_data['totals'], 'bytes'),
            'union_count': n,
            'union_bytes': b,
        },
        'cohorts': [c1, c2] + cohorts,
        'parked': parked,
    }


def on_term(signum, frame):
    for p in CHILD:
        if p.poll() is None:
            p.terminate()
    log('runner_terminated', signal=signum)
    os._exit(143)


def main():
    global LEDGER
    R.mkdir(exist_ok=True)
    lock = open(R / 'runner.lock', 'a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('another runner holds the lock')
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    if (R / 'ledger.json').exists():
        LEDGER = json.loads((R / 'ledger.json').read_text())
        log('runner_resume', cohorts=len(LEDGER['cohorts']), parked=len(LEDGER['parked']))
    else:
        LEDGER = init_ledger()
        log('runner_first_start', cohorts=len(LEDGER['cohorts']), parked=len(LEDGER['parked']))
    LEDGER['runs'].append({'pid': os.getpid(), 'at': utc()})
    (R / 'runner.pid').write_text(str(os.getpid()))
    save('started')
    try:
        while True:
            lay_out()
            for c in LEDGER['cohorts']:
                if c['state'] == 'imported':
                    publish(c)
            nxt = next((c for c in LEDGER['cohorts'] if c['state'] not in TERMINAL), None)
            if nxt is None:
                break
            wait_for_volume()
            if nxt['state'] == 'pending':
                pin(nxt)
            if nxt['state'] == 'staging':
                stage(nxt)
            if nxt['state'] in ('staged', 'importing'):
                import_(nxt)
        write_status('queue_drained')
        log('queue_drained', totals=LEDGER['totals'], parked=len(LEDGER['parked']))
    except SystemExit as e:
        log('runner_stopped', reason=str(e))
        write_status('stopped: ' + str(e)[:120])
    except Exception as e:
        log('runner_error', error_type=type(e).__name__, reason=str(e)[:400])
        write_status('error: ' + type(e).__name__)
        raise


if __name__ == '__main__':
    main()

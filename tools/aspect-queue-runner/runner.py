#!/usr/bin/env python3
"""Single-lane durable queue runner for the retained Frame.io census.

Resumes from ledger.json after any restart. A source that already has a native
mapping, a UUID directory or a same-basename file in the preservation tree is never
staged or uploaded again. Per-source exceptions are parked with a reason.
"""

import datetime
import fcntl
import glob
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

import cold_resume
import queue_policy as policy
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
MEDIA_ROOT = absolute(cfg_data['source_root']) if cfg_data.get('source_locators') else BASE
if not MEDIA_ROOT.is_relative_to(VOLUME) or MEDIA_ROOT == VOLUME:
    raise ValueError('Retained source root must be inside the preservation volume')
for ancestor in (MEDIA_ROOT, *MEDIA_ROOT.parents):
    if ancestor == VOLUME:
        break
    if ancestor.is_symlink():
        raise ValueError('Retained source root contains a symlink')
PRIMARY = required(cfg_data, 'primary_team')
SECONDARY = required(cfg_data, 'secondary_team')
TEAM_NAME, ROUTES = policy.team_config(cfg_data)
TEAM_ORDER = list(TEAM_NAME)
HELD = cfg_data['held']
if (
    len(TEAM_NAME) < 2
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
RESERVATIONS = absolute(cfg_data['reservations']) if cfg_data.get('reservations') else None
EXTERNAL = [str(absolute(p)) for p in cfg_data.get('external_mappings', [])]
REPIN = cfg_data.get('repin', [])
if not isinstance(REPIN, list) or not all(isinstance(x, str) and x for x in REPIN):
    raise ValueError('repin')
SIDECAR_SUFFIX = cfg_data.get('resume_sidecar_suffix', '.validator.json')
WORKER_SHA = 'a94840e628a7aa7adbfbc85ecebf0974e0e60fe6a8323317eb49eaa04dcc5ddf'
TERMINAL = (
    'published',
    'parked',
    'publish_blocked',
    'reconciled_external',
    'exact_copy_skipped',
)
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
                'reconciled_external',
                'exact_copy_skipped',
            )
        },
        'parked_sources': len(LEDGER['parked']),
        'external_sources': len(LEDGER.get('external', {})),
        'skipped_exact_copy': len(LEDGER.get('skipped_exact_copy', [])),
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


def external_rows():
    """Exact-mapping rows written by the owner's disjoint lane; read only, never written here."""
    rows = []
    for pat in EXTERNAL:
        paths = sorted(glob.glob(pat)) if glob.has_magic(pat) else [pat]
        for f in paths:
            rows += policy.mapping_rows(f)
    return rows


def take_file(c, f):
    c['files'] = [x for x in c['files'] if x['id'] != f['id']]
    c['bytes'] -= f['bytes']


def reconcile():
    """Queue-tail reservation, exact external reconciliation and re-pins, before pinning.

    Only pending cohorts change; a cohort already staging belongs to this runner.
    The ledger stays the single record and this runner its single writer.
    """
    if not (EXTERNAL or RESERVATIONS or REPIN):
        return True
    try:
        rows, held = external_rows(), policy.reserved(RESERVATIONS)
        evidence = staged_evidence() if rows else {}
    except (OSError, ValueError) as e:
        # A half-written file from the other lane must not let its sources be pinned.
        log('external_unreadable', error_type=type(e).__name__, reason=str(e)[:300])
        write_status('waiting_for_external_lane_files')
        return False
    ext = LEDGER.setdefault('external', {})
    pending = {
        f['id']: (c, f) for c in LEDGER['cohorts'] if c['state'] == 'pending' for f in c['files']
    }
    waiting = {sid: e for sid, e in ext.items() if e['state'] == 'reserved'}
    # The planned team is always the cohort's, also for legacy files without one.
    files = {sid: dict(f, team=c['team']) for sid, (c, f) in pending.items()}
    files.update({sid: dict(e['file'], team=e['team']) for sid, e in waiting.items()})
    for sid, f in files.items():
        r = evidence.get(sid, {})
        f['local_sha256'] = r.get('local_sha256') if r.get('bytes') == f['bytes'] else None
    accepted, conflicts = policy.exact_external(rows, files, ROOT)
    changed = False
    for sid, row in accepted.items():
        if sid in pending:
            c, f = pending.pop(sid)
            take_file(c, f)
            folder, cohort = c['folder'], c['cohort']
        else:
            folder, cohort = waiting[sid]['folder'], waiting[sid]['cohort']
        ext[sid] = {
            'source_id': sid,
            'state': 'imported_external',
            'folder': folder,
            'cohort': cohort,
            'team_id': row['team_id'],
            'aspect_id': row['aspect_id'],
            'bytes': row['bytes'],
            'local_sha256': row['local_sha256'],
            'path': str(policy.source_path(ROOT, files[sid])),
            'mapping_file': row['mapping_file'],
            'at': utc(),
        }
        log('external_reconciled', source_id=sid, cohort=cohort)
        changed = True
    for sid, reason in conflicts.items():
        if sid in pending:
            c, f = pending.pop(sid)
            park_source(c, f, reason + '; not replayed')
            changed = True
        elif sid in waiting:
            e = waiting[sid]
            f = e['file']
            # Reservation already removed this file from its original cohort's totals.
            park_source(dict(e, files=[f], bytes=f['bytes']), f, reason + '; not replayed')
            e.update(state='parked', reason=reason + '; not replayed')
            changed = True
    for sid in sorted(held & set(pending)):
        c, f = pending.pop(sid)
        take_file(c, f)
        ext[sid] = {
            'source_id': sid,
            'state': 'reserved',
            'folder': c['folder'],
            'cohort': c['cohort'],
            'team': c['team'],
            'file': f,
            'at': utc(),
        }
        log('source_reserved_external', source_id=sid, cohort=c['cohort'])
        changed = True
    changed = repin() or changed
    for c in LEDGER['cohorts']:
        if c['state'] == 'pending' and not c['files']:
            c['state'] = 'reconciled_external'
            log('cohort_reconciled_external', cohort=c['cohort'])
            changed = True
    if changed:
        save('reconciled')
    return True


def repin():
    """Return configured parked sources to a pending cohort once; pin decides import-only."""
    done = LEDGER.setdefault('repinned', [])
    groups = {}
    for p in LEDGER['parked']:
        sid = p['source_id']
        if sid in REPIN and sid not in done and p.get('file') and p.get('team'):
            groups.setdefault((p['folder'], p['team'], p['cohort']), []).append(p)
    for (folder, team, cohort), rows in groups.items():
        files = [dict(r['file'], team=team) for r in rows]
        LEDGER['cohorts'].append(
            {
                'cohort': f'{cohort}-repin{len(done) + 1:02d}',
                'folder': folder,
                'team': team,
                'team_basis': 'repin of ' + cohort,
                'routing_version': 1,
                'files': files,
                'bytes': sum(f['bytes'] for f in files),
                'state': 'pending',
                'runner': True,
            }
        )
        done.extend(r['source_id'] for r in rows)
        log('sources_repinned', cohort=cohort, sources=[r['source_id'] for r in rows])
    return bool(groups)


def account_external(prior):
    """Count published external receipts once, only when that exactly closes the union gap.

    A receipt counts when the external lane's own mapping names the same source,
    native ID and bytes, whether or not that source was ever planned here.
    """
    t = LEDGER['totals']
    counted = LEDGER.setdefault('external_union', [])
    if not EXTERNAL or (len(prior), sum(r['bytes'] for r in prior)) == (
        t['union_count'],
        t['union_bytes'],
    ):
        return
    try:
        rows = external_rows()
    except (OSError, ValueError):
        return
    known = {(r['source_id'], r.get('aspect_id'), r.get('bytes')) for r in rows}
    gap = [
        r
        for r in prior
        if r['source_id'] not in counted and (r['source_id'], r['aspect_id'], r['bytes']) in known
    ]
    n, b = len(prior) - len(gap), sum(r['bytes'] for r in prior) - sum(r['bytes'] for r in gap)
    if gap and (n, b) == (t['union_count'], t['union_bytes']):
        t['union_count'] += len(gap)
        t['union_bytes'] += sum(r['bytes'] for r in gap)
        counted.extend(r['source_id'] for r in gap)
        ext = LEDGER.setdefault('external', {})
        for r in gap:
            if r['source_id'] in ext:
                ext[r['source_id']]['union_counted'] = True
        log('external_union_counted', sources=len(gap))


def staged_evidence():
    """Verified stage rows from ledger cohorts whose import never started."""
    out = {}
    for c in LEDGER['cohorts']:
        log_path = (c.get('stage') or {}).get('log')
        if not log_path or 'import' in c or c['state'] in ('importing', 'imported', 'published'):
            continue
        for r in read_events(log_path):
            if (
                r.get('event') == 'verified'
                and r.get('source_range_and_etag')
                and r.get('full_audio_video_decode')
                and isinstance(r.get('local_sha256'), str)
            ):
                out.setdefault(r['asset_id'], r)
    return out


def import_only_ok(f, r):
    try:
        p = policy.source_path(ROOT, f)
        return (
            r is not None
            and r.get('asset_id') == f['id']
            and r.get('bytes') == f['bytes']
            and p.is_file()
            and p.stat().st_size == f['bytes']
            and (not f.get('source_locator') or policy.retained_stage_matches(p, f, r))
        )
    except (OSError, KeyError, TypeError, ValueError):
        return False


def cold_resume_check(c):
    """Read-only validator check of retained partials after a writer exit."""
    files = []
    for f in c['files']:
        row = {'source_id': f['id']}
        try:
            original = policy.source_path(ROOT, f)
        except (OSError, KeyError, TypeError, ValueError) as e:
            files.append(dict(row, status='refused', reason=str(e)))
            continue
        partial = original.with_name(original.name + '.partial')
        sidecar = partial.with_name(partial.name + SIDECAR_SUFFIX)
        if partial.is_symlink() or sidecar.is_symlink():
            row.update(status='refused', reason='retained partial or validator is a symlink')
        elif not partial.exists():
            row['status'] = 'no_retained_partial'
        elif not sidecar.exists():
            row['status'] = 'no_validator_sidecar'
        else:
            try:
                if json.loads(sidecar.read_text()).get('partial') != str(partial):
                    raise cold_resume.Refused('validator names a different retained partial')
                plan = cold_resume.validate(
                    sidecar,
                    source_id=f['id'],
                    volume_uuid=VOL_UUID,
                    volume_uuid_of=lambda p: VOL_UUID if volume_ok() else None,
                )
                if pathlib.Path(plan['partial']) != partial:
                    raise cold_resume.Refused('validator names a different retained partial')
                row.update(status='resume_ready', offset=plan['offset'], total=plan['total'])
            except (cold_resume.Refused, OSError, ValueError) as e:
                row.update(status='refused', reason=str(e))
        files.append(row)
    ready = [r for r in files if r['status'] == 'resume_ready']
    summary = (
        f'{len(ready)} retained partial(s) validated for cold resume with cold_resume.py at the '
        'queue-drain boundary; nothing restarted from zero'
        if ready
        else 'retained partial is not resumed (no validator-safe cold resume)'
    )
    return summary, files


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
            and MEDIA_ROOT.is_dir()
            and not MEDIA_ROOT.is_symlink()
            and MEDIA_ROOT.stat().st_dev == VOLUME.stat().st_dev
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
    take_file(c, f)
    LEDGER['parked'].append(
        {
            'source_id': f['id'],
            'name': f['name'],
            'bytes': f['bytes'],
            'folder': c['folder'],
            'cohort': c['cohort'],
            'team': c.get('team'),
            'file': f,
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
    evidence = staged_evidence()
    import_only = []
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
        elif f['id'] in mapped:
            reason = 'source already has a native mapping; not replayed'
        elif import_only_ok(f, evidence.get(f['id'])):
            # Verified-staged original: import only, never staged again.
            take_file(c, f)
            import_only.append((f, evidence[f['id']]))
            continue
        elif f.get('retained_locator_required'):
            reason = (
                'retained locator or verified-stage evidence unavailable; no download or overwrite'
            )
        elif f['id'] in uuids:
            reason = 'source UUID already owns a directory in the preservation tree; untouched'
        elif f['name'] in names or f['name'] + '.partial' in names:
            reason = 'same basename already exists in the preservation tree; untouched under the same-basename guard'
        if reason:
            park_source(c, f, reason)
    if import_only:
        add_import_only(c, import_only)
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


def add_import_only(c, items):
    """Queue verified-staged originals as a staged cohort that goes straight to import."""
    io = {
        'cohort': c['cohort'] + '-io',
        'folder': c['folder'],
        'team': c['team'],
        'team_basis': c.get('team_basis'),
        'routing_version': c.get('routing_version'),
        'files': [f for f, _ in items],
        'bytes': sum(f['bytes'] for f, _ in items),
        'state': 'staged',
        'runner': True,
        'import_only': True,
    }
    if io['routing_version'] is None:
        io.pop('routing_version')
    out = cohort_dir(io) / 'stage.out'
    rows = [r for _, r in items]
    rows.append({'event': 'batch_complete', 'files': len(rows), 'bytes': io['bytes'], 'utc': utc()})
    out.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows))
    io['stage'] = {'log': str(out), 'seconds': None, 'import_only': True}
    LEDGER['cohorts'].insert(LEDGER['cohorts'].index(c) + 1, io)
    log('import_only_queued', cohort=io['cohort'], sources=[f['id'] for f in io['files']])
    save('import_only_queued', io)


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
    if any(f.get('retained_locator_required') for f in c['files']):
        park(c, 'retained-source mode never launches the download worker')
        return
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
            summary, files = cold_resume_check(c)
            park(
                c,
                'staging interrupted after a transfer start; ' + summary,
                [{'stage_log': str(out), 'cold_resume': files}],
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
    last = ev[-1]
    by_id, missing, coherent = policy.stage_split([f['id'] for f in c['files']], ev)
    keep = [f for f in c['files'] if f['id'] not in missing]
    if (
        not coherent
        or not keep
        or (last.get('files'), last.get('bytes')) != (len(keep), sum(f['bytes'] for f in keep))
        or any(by_id[f['id']].get('bytes') != f['bytes'] for f in keep)
    ):
        park(c, 'stage terminal does not match the pinned cohort scope', [{'stage_log': str(out)}])
        return
    for f in [f for f in c['files'] if f['id'] in missing]:
        park_source(c, f, 'not verified by the stage terminal; parked alone, siblings continue')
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


def skip_exact_copies(c, spec):
    """Skip staged files whose staging hash and bytes equal a confirmed native mapping in the team.

    Uses only the local_sha256 recorded at staging; nothing is hashed again. No credit
    is taken and every source ID stays on record with the first mapping it equals.
    """
    index = policy.exact_copy_index(receipt_rows() + scratch_rows() + external_rows())
    keep = []
    for r, p, rx in spec:
        f = next(x for x in c['files'] if x['id'] == r['asset_id'])
        first = index.get((c['team'], r.get('local_sha256'), f['bytes']))
        if first is None or first['source_id'] == f['id']:
            keep.append((r, p, rx))
            continue
        take_file(c, f)
        entry = {
            'source_id': f['id'],
            'name': f['name'],
            'bytes': f['bytes'],
            'team_id': c['team'],
            'local_sha256': r['local_sha256'],
            'cohort': c['cohort'],
            'state': 'skipped_exact_copy',
            'first_source_id': first['source_id'],
            'first_aspect_id': first['aspect_id'],
            'credit': False,
            'at': utc(),
        }
        c.setdefault('exact_copies', []).append(entry)
        LEDGER.setdefault('skipped_exact_copy', []).append(entry)
        log('skipped_exact_copy', source_id=f['id'], first_source_id=first['source_id'])
    return keep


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
    byid = {f['id']: f for f in c['files']}
    # Sources parked alone or skipped keep their stage rows; only the remaining scope counts.
    rows = [r for r in ev if r.get('event') == 'verified' and r.get('asset_id') in byid]
    fresh_start = c['state'] == 'staged' and not (d / 'upload-result.json').exists()
    spec = []
    for r in rows:
        f = byid[r['asset_id']]
        try:
            p = policy.source_path(ROOT, f)
        except (OSError, KeyError, TypeError, ValueError):
            if not fresh_start:
                park(c, 'staged source locator is invalid; nothing replayed')
                return
            park_source(c, f, 'staged source locator is invalid; parked alone')
            continue
        if not (
            p.name == f['name']
            and f['bytes'] == r['bytes']
            and p.is_file()
            and not p.is_symlink()
            and p.stat().st_size == f['bytes']
            and r.get('source_range_and_etag')
            and r.get('full_audio_video_decode')
            and (not f.get('source_locator') or policy.retained_stage_matches(p, f, r))
        ):
            if not fresh_start:
                park(
                    c,
                    'staged file or verification flags differ from the stage record',
                    [{'source_id': f['id']}],
                )
                return
            park_source(
                c, f, 'staged file or verification flags differ from the stage record; parked alone'
            )
            continue
        spec.append((r, p, pattern(p)))
    if fresh_start:
        spec = skip_exact_copies(c, spec)
        byid = {f['id']: f for f in c['files']}
        if not spec:
            if c.get('exact_copies'):
                c['state'] = 'exact_copy_skipped'
                log('cohort_exact_copy_skipped', cohort=c['cohort'])
                save('exact_copy_skipped', c)
            else:
                park(c, 'no staged source passed its per-file checks')
            return
        save('import_checked', c)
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
                path=str(p),
                bytes=f['bytes'],
                local_sha256=r['local_sha256'],
                team_id=c['team'],
                aspect_id=a['id'],
                aspect_name=a['name'],
            )
        )
    if unresolved and mapping and not interrupted:
        # Each unresolved source parks alone; its resolved siblings continue.
        for u in unresolved:
            park_source(
                c,
                byid[u['source_id']],
                'exact native readback unresolved for this staged source; nothing replayed; parked alone',
            )
        unresolved_isolated, unresolved = unresolved, []
        spec = [x for x in spec if x[0]['asset_id'] in {m['source_id'] for m in mapping}]
    else:
        unresolved_isolated = []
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
            'source_ids': [x[0]['asset_id'] for x in spec]
            + [u['source_id'] for u in unresolved_isolated],
            'count': len(spec) + len(unresolved_isolated),
            'bytes': c['bytes'] + sum(byid[u['source_id']]['bytes'] for u in unresolved_isolated),
            'before_target_ids': sorted(known),
        },
        provider,
    ]
    if unresolved_isolated:
        nev.append({'event': 'isolated_unresolved', 'sources': unresolved_isolated})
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
    account_external(prior)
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
            routed = policy.route(f, ROUTES)
            precedent = parents if len(parents) == 1 else projects if not parents else set()
            if routed and len(precedent) == 1 and precedent != {routed}:
                parked.append(
                    dict(p, reason='folder route conflicts with a receipt precedent', cohort=None)
                )
                continue
            if routed:
                team, basis, rule = routed, 'configured folder route', 'route'
            elif len(parents) == 1:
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
            if team not in TEAM_NAME:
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
        for team in TEAM_ORDER:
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
    locators = None
    if cfg_data.get('source_locators'):
        locators = policy.load_source_locators(absolute(cfg_data['source_locators']), MEDIA_ROOT)
        policy.bind_source_locators(LEDGER, locators, R / 'cohorts')
    LEDGER['runs'].append({'pid': os.getpid(), 'at': utc()})
    (R / 'runner.pid').write_text(str(os.getpid()))
    save('started')
    try:
        while True:
            if not reconcile():
                time.sleep(60)
                continue
            if locators is not None:
                policy.bind_source_locators(LEDGER, locators, R / 'cohorts')
            for c in LEDGER['cohorts']:
                if c['state'] == 'imported':
                    publish(c)
            nxt = next((c for c in LEDGER['cohorts'] if c['state'] not in TERMINAL), None)
            if nxt is None:
                break
            wait_for_volume()
            # The volume wait can be long; pin only against a fresh view of the other lane.
            if not reconcile() or nxt['state'] in TERMINAL:
                continue
            if locators is not None:
                policy.bind_source_locators(LEDGER, locators, R / 'cohorts')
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

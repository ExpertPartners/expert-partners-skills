"""Pure queue decisions for runner.py, with no installation settings or side effects."""

import csv
import hashlib
import json
import pathlib
import re

HEX64 = re.compile(r'[0-9a-f]{64}')
KEY = re.compile(r'[\w.-]+')


def text(value):
    return isinstance(value, str) and bool(value.strip())


def team_config(cfg):
    """Return ordered team id -> label, plus (prefix, team id) folder routes.

    Two-team configurations keep working unchanged. A five-team configuration adds
    `teams` entries ({key, id, name}) and `routes` ({prefix, team}) that name a team
    by key, so private team IDs stay in the private configuration file only.
    """
    names = {}
    for tid, name in (
        (cfg['primary_team'], cfg['primary_name']),
        (cfg['secondary_team'], cfg['secondary_name']),
    ):
        if not text(tid) or not text(name) or tid in names:
            raise ValueError('primary and secondary teams')
        names[tid] = name
    keys = {}
    for t in cfg.get('teams', []):
        if (
            not isinstance(t, dict)
            or not isinstance(t.get('key'), str)
            or not KEY.fullmatch(t['key'])
            or not text(t.get('id'))
            or not text(t.get('name'))
            or t['key'] in keys
        ):
            raise ValueError('teams')
        if names.get(t['id'], t['name']) != t['name']:
            raise ValueError('teams')
        names[t['id']] = t['name']
        keys[t['key']] = t['id']
    routes = {}
    for r in cfg.get('routes', []):
        if not isinstance(r, dict) or not text(r.get('prefix')) or r.get('team') not in keys:
            raise ValueError('routes')
        if routes.get(r['prefix'], keys[r['team']]) != keys[r['team']]:
            raise ValueError('routes')
        routes[r['prefix']] = keys[r['team']]
    ordered = sorted(routes.items(), key=lambda kv: (-len(kv[0]), kv[0]))
    return names, ordered


def route(folder, routes):
    """Team id of the longest configured folder prefix, matched at a path boundary, else None."""
    return next(
        (
            team
            for prefix, team in routes
            if folder == prefix.rstrip('/') or folder.startswith(prefix.rstrip('/') + '/')
        ),
        None,
    )


def reserved(path):
    """Source IDs the owner's disjoint lane has reserved; None leaves the lane unconfigured."""
    if path is None:
        return set()
    p = pathlib.Path(path)
    data = json.loads(p.read_text())
    ids = data.get('reserved') if isinstance(data, dict) else data
    if not isinstance(ids, list) or not all(text(x) for x in ids):
        raise ValueError('reservation file must list source IDs')
    return set(ids)


def mapping_rows(path):
    data = json.loads(pathlib.Path(path).read_bytes())
    if not isinstance(data, list):
        raise ValueError('mapping file must hold a list')
    return [
        dict(r, mapping_file=str(path)) for r in data if isinstance(r, dict) and r.get('source_id')
    ]


def source_path(root, f):
    """Resolve an exact identity-bound locator, otherwise the legacy worker path."""
    locator = f.get('source_locator')
    if locator is None:
        if f.get('retained_locator_required'):
            raise ValueError('retained source has no exact locator')
        base = pathlib.Path(root)
        path = base / f['id'] / f['name']
        if path.parent != base / f['id']:
            raise ValueError('invalid legacy source path')
    else:
        if not isinstance(locator, dict) or (
            locator.get('source_id'),
            locator.get('name'),
            locator.get('bytes'),
            locator.get('source_project_id'),
            locator.get('source_parent_id'),
        ) != (f['id'], f['name'], f['bytes'], f['project'], f['parent']):
            raise ValueError('retained locator differs from the planned source identity')
        base = pathlib.Path(locator['source_root'])
        path = pathlib.Path(locator['local_path'])
    if (
        not base.is_absolute()
        or not path.is_absolute()
        or '..' in base.parts
        or '..' in path.parts
        or not path.is_relative_to(base)
        or path == base
        or path.name != f['name']
    ):
        raise ValueError('source path is outside its exact root or basename')
    for node in (path, *path.parents):
        if node.is_symlink():
            raise ValueError('source path contains a symlink')
        if node == base:
            break
    return path


def load_source_locators(path, source_root):
    """Read the retained metadata CSV, never search the tree by basename."""
    root = pathlib.Path(source_root)
    if not root.is_absolute() or '..' in root.parts:
        raise ValueError('source_root must be absolute')
    out, paths = {}, {}
    with pathlib.Path(path).open(newline='') as stream:
        for raw in csv.DictReader(stream):
            keys = (
                'source_id',
                'name',
                'bytes',
                'source_project_id',
                'source_parent_id',
                'local_path',
            )
            if not all(text(raw.get(k)) for k in keys):
                raise ValueError('incomplete retained locator')
            row = {k: raw[k] for k in keys}
            row['bytes'] = int(row['bytes'])
            if row['bytes'] <= 0:
                raise ValueError('retained locator bytes must be positive')
            row['source_root'] = str(root)
            f = dict(
                id=row['source_id'],
                name=row['name'],
                bytes=row['bytes'],
                project=row['source_project_id'],
                parent=row['source_parent_id'],
                source_locator=row,
            )
            resolved = str(source_path(root, f))
            sid = row['source_id']
            if sid in out or resolved in paths:
                raise ValueError('duplicate source ID or retained path in locator CSV')
            out[sid], paths[resolved] = row, sid
    if not out:
        raise ValueError('retained locator CSV is empty')
    return out


def retained_stage_matches(path, f, row):
    """Legacy stage evidence applies to a retained path only when its bytes match."""
    expected = row.get('local_sha256')
    if not (
        isinstance(expected, str)
        and HEX64.fullmatch(expected)
        and row.get('asset_id') == f['id']
        and row.get('bytes') == f['bytes']
        and row.get('source_range_and_etag')
        and row.get('full_audio_video_decode')
    ):
        return False
    try:
        before = path.stat()
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        after = path.stat()
        fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
        return (
            before.st_size == f['bytes']
            and all(getattr(before, field) == getattr(after, field) for field in fields)
            and digest == expected
        )
    except OSError:
        return False


def bind_source_locators(ledger, locators, cohort_root=None):
    """Bind active rows only, without changing historical mappings or replaying anything."""
    # A staging cohort already owns its worker and pinned download paths.
    files = [
        f
        for c in ledger['cohorts']
        if (
            c['state'] == 'pending'
            or (
                c['state'] == 'staged'
                and cohort_root is not None
                and not (pathlib.Path(cohort_root) / c['cohort'] / 'upload-result.json').exists()
            )
        )
        and not c.get('import', {}).get('mapping')
        for f in c['files']
    ]
    files += [e['file'] for e in ledger.get('external', {}).values() if e['state'] == 'reserved']
    updates = []
    for f in files:
        row = locators.get(f['id'])
        if row is None and f.get('source_locator') is not None:
            raise ValueError('existing retained locator is absent from the current crosswalk')
        if row is not None:
            candidate = dict(f, source_locator=row)
            source_path(row['source_root'], candidate)
            if f.get('source_locator') not in (None, row):
                raise ValueError('existing retained locator changed')
        updates.append((f, row))
    for f, row in updates:
        f['retained_locator_required'] = True
        if row is not None:
            f['source_locator'] = dict(row)


def exact_row(row, f, root):
    """Reason the row is not an exact native mapping for planned file f, or None."""
    planned = dict(f)
    planned.setdefault('id', row['source_id'])
    try:
        expected = str(source_path(root, planned))
    except (OSError, KeyError, TypeError, ValueError):
        return 'external mapping has an invalid source locator'
    if f.get('source_locator') and not row.get('path'):
        return 'external mapping needs the explicit retained path'
    path = row.get('path') or str(
        pathlib.Path(root) / row['source_id'] / str(row.get('original_basename'))
    )
    if path != expected:
        return 'external mapping path differs from the planned original'
    if type(row.get('bytes')) is not int or row['bytes'] != f['bytes']:
        return 'external mapping bytes differ from the planned original'
    if not isinstance(row.get('local_sha256'), str) or not HEX64.fullmatch(row['local_sha256']):
        return 'external mapping has no exact SHA-256'
    if not isinstance(f.get('local_sha256'), str) or not HEX64.fullmatch(f['local_sha256']):
        return 'verified-stage SHA-256 is unavailable for the planned original'
    if row['local_sha256'] != f['local_sha256']:
        return 'external mapping SHA-256 differs from the verified-stage original'
    if not text(row.get('aspect_id')) or not text(row.get('team_id')):
        return 'external mapping lacks a native ID or team'
    if f.get('team') and row['team_id'] != f['team']:
        return 'external mapping team differs from the planned team'
    return None


def exact_external(rows, files, root):
    """Split external rows for planned files into exact mappings and conflicts.

    files maps source ID -> {name, bytes, local_sha256, team?}.
    Rows for other sources are ignored.
    Repeated identical rows are one mapping; differing rows for one source conflict.
    """
    accepted, conflicts = {}, {}
    for row in rows:
        sid = row['source_id']
        f = files.get(sid)
        if f is None or sid in conflicts:
            continue
        reason = exact_row(row, f, root)
        if reason:
            conflicts[sid] = reason
            accepted.pop(sid, None)
            continue
        ident = (row['aspect_id'], row['bytes'], row['local_sha256'], row['team_id'])
        old = accepted.get(sid)
        if old and (old['aspect_id'], old['bytes'], old['local_sha256'], old['team_id']) != ident:
            conflicts[sid] = 'conflicting external mappings for one source'
            accepted.pop(sid)
            continue
        accepted.setdefault(sid, row)
    return accepted, conflicts


def exact_copy_index(rows):
    """First confirmed native mapping per (team, local SHA-256, bytes)."""
    index = {}
    for r in rows:
        if (
            text(r.get('team_id'))
            and text(r.get('aspect_id'))
            and isinstance(r.get('local_sha256'), str)
            and HEX64.fullmatch(r['local_sha256'])
            and type(r.get('bytes')) is int
        ):
            index.setdefault((r['team_id'], r['local_sha256'], r['bytes']), r)
    return index


def stage_split(file_ids, events):
    """Verified rows by source, sources without one, and whether the terminal is coherent.

    Extra or repeated verified rows make the whole stage record unusable.
    """
    rows = [r for r in events if r.get('event') == 'verified']
    ids = [r.get('asset_id') for r in rows]
    if len(ids) != len(set(ids)) or not set(ids) <= set(file_ids):
        return {}, [], False
    by_id = {r['asset_id']: r for r in rows}
    return by_id, [i for i in file_ids if i not in by_id], True

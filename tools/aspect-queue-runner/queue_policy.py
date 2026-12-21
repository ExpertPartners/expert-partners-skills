"""Pure queue decisions for runner.py, with no installation settings or side effects."""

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


def exact_row(row, f, root):
    """Reason the row is not an exact native mapping for planned file f, or None."""
    expected = str(pathlib.Path(root) / row['source_id'] / f['name'])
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

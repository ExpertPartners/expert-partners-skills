"""Frame.io-exact layout for verified staged originals.

Inside the transfer base only, each verified original gets a hard link at
``<layout root>/<project name>/<Frame.io folder path>/<displayed name>``. A hard
link shares the verified bytes, so nothing is copied, re-encoded or renamed in the
staging tree. Source IDs stay in the ledger's tracking records, never in a path.
"""

import errno
import os
import pathlib
import re

# The volume cannot hold a second name for the file; retrying will not help.
NO_HARD_LINKS = {errno.ENOTSUP, errno.EOPNOTSUPP, errno.EXDEV, errno.EMLINK}

# A dot-extension of 1 to 8 letters or digits, as written by staging tools.
EXTENSION = re.compile(r'\.[A-Za-z0-9]{1,8}')


class LayoutRefused(ValueError):
    """The exact Frame.io name or folder cannot be written without changing it."""


def component(name, what):
    """Return a name unchanged when it is a single valid path component."""
    if not isinstance(name, str) or name in ('', '.', '..') or '/' in name or '\x00' in name:
        raise LayoutRefused(f'{what} cannot be written exactly as one folder or file name')
    if len(os.fsencode(name)) > 255:
        raise LayoutRefused(f'{what} is longer than the volume allows')
    return name


def displayed_name(frameio_name, on_disk_name):
    """Return the name Frame.io displays, and any extension only the disk copy has.

    The displayed name is the Frame.io asset name exactly, without Unicode
    normalization, trimming or an added extension. If the staged copy carries one
    extra trailing extension that Frame.io does not display, the layout drops it
    and reports it for tracking. Any other difference is refused.
    """
    component(frameio_name, 'Frame.io file name')
    if on_disk_name == frameio_name:
        return frameio_name, None
    extra = on_disk_name[len(frameio_name) :]
    if on_disk_name.startswith(frameio_name) and EXTENSION.fullmatch(extra):
        return frameio_name, extra
    raise LayoutRefused('staged file name differs from the Frame.io name beyond a hidden extension')


def relative_path(project_name, folder_path, frameio_name, on_disk_name):
    """Return the layout path relative to the layout root and the hidden extension."""
    parts = [component(project_name, 'Frame.io project name')]
    if folder_path:
        parts += [component(p, 'Frame.io folder name') for p in folder_path.split('/')]
    name, hidden = displayed_name(frameio_name, on_disk_name)
    return pathlib.PurePosixPath(*parts, name), hidden


def place(root, rel, staged):
    """Hard-link one staged original at its exact layout path; never overwrite.

    Returns ``'linked'`` or ``'already_linked'`` when the path already holds the
    same file. Any other file at the path is refused.
    """
    root, staged = pathlib.Path(root), pathlib.Path(staged)
    dest = root / rel
    if staged.is_symlink() or not staged.is_file():
        raise LayoutRefused('staged original is missing or not a regular file')
    for parent in reversed(dest.parents):
        if parent.is_relative_to(root) and parent.is_symlink():
            raise LayoutRefused('layout folder is a symbolic link')
    if dest.is_symlink():
        raise LayoutRefused('a symbolic link already holds the exact layout name')
    if dest.exists():
        if os.path.samefile(dest, staged):
            return 'already_linked'
        raise LayoutRefused('a different file already holds the exact layout name')
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(staged, dest, follow_symlinks=False)
    except OSError as e:
        if e.errno in NO_HARD_LINKS:
            raise LayoutRefused(
                'the volume cannot hard-link this file: ' + errno.errorcode[e.errno]
            )
        raise
    return 'linked'

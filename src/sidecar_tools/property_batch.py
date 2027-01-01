"""Read or set canonical properties in deterministic glob-selected sidecars."""
from glob import glob, has_magic
import os
from pathlib import Path
from xml.parsers.expat import ExpatError

from .detection import resolve_profile
from .mappings import load_override
from .properties import PropertyError, get_file, set_file


def expand_paths(patterns, *, create_missing=False, writing=False):
    """Plan all paths before writes; unmatched globs never create filenames."""
    if not patterns:
        raise PropertyError('At least one path or glob is required')
    selected = {}
    for pattern in patterns:
        pattern = str(pattern)
        literal = Path(pattern)
        if literal.is_file():
            matches = [literal]
        elif literal.exists() or literal.is_symlink():
            raise PropertyError(f'Expected a regular file: {literal}')
        elif has_magic(pattern):
            matches = [Path(name) for name in glob(pattern, recursive=True) if Path(name).is_file()]
            if not matches:
                raise PropertyError(f'Pattern matched no files: {pattern}')
        elif create_missing:
            matches = [literal]
        else:
            raise FileNotFoundError(literal)
        for path in matches:
            path = path.absolute()
            if writing and path.is_symlink():
                raise PropertyError(f'Destination must not be a symbolic link: {path}')
            key = os.path.normcase(str(path.resolve()))
            if key in selected:
                continue
            if writing and path.exists() and any(previous.exists() and os.path.samefile(path, previous)
                                                 for previous in selected.values()):
                raise PropertyError(f'Destinations alias the same file: {path}')
            selected[key] = path
    return [selected[key] for key in sorted(selected)]


def properties_batch(patterns, *, operation, field_id=None, values=None, profile=None,
                     overrides=(), item_index=0, catalog=None,
                     create_missing=False, image_name=None, dry_run=False, continue_on_error=False):
    """Return per-file reports; writes are atomic per file, not per batch."""
    if operation not in ('get', 'set'):
        raise PropertyError('operation must be get or set')
    if operation == 'get' and create_missing:
        raise PropertyError('get cannot create files')
    if operation == 'set' and values is None:
        raise PropertyError('set requires property values')
    paths = expand_paths(patterns, create_missing=create_missing, writing=operation == 'set')
    if image_name is not None and len(paths) > 1:
        raise PropertyError('image_name can only be used with one selected file')
    report = {'operation': operation, 'files': [], 'planned': len(paths), 'failed': 0,
              'written': 0, 'not_processed': 0, 'dry_run': dry_run}
    for path in paths:
        row = {'path': str(path)}
        try:
            selected, selection = resolve_profile(path, profile, catalog=catalog, allow_missing=create_missing)
            for override in overrides:
                selected = load_override(selected, override, catalog=catalog)
            row.update(profile=selected.id, profile_selection=selection,
                       overrides=list(selected.applied_overrides))
            if operation == 'get':
                row.update(get_file(path, selected, field_id, item_index=item_index, catalog=catalog))
                row['profile_selection'] = selection
                row['status'] = 'error' if row['failed'] else 'ok'
            else:
                result = set_file(path, selected, values, item_index=item_index, catalog=catalog,
                                  create_missing=create_missing,
                                  image_name=image_name, dry_run=dry_run)
                row.update(result.to_dict(), status='ok', dry_run=dry_run)
                report['written'] += int(result.written)
        except (ValueError, KeyError, OSError, ExpatError) as exc:
            row.update(status='error', error=str(exc))
        report['files'].append(row)
        report['failed'] += int(row['status'] == 'error')
        if row['status'] == 'error' and not continue_on_error:
            break
    report['not_processed'] = len(paths) - len(report['files'])
    return report

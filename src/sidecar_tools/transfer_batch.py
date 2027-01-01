"""Deterministic glob expansion, sidecar pairing and per-file batch transfers."""
from dataclasses import dataclass
from glob import glob
import os
from pathlib import Path
import re

from .transfer import TransferError, transfer_files
from .detection import resolve_transfer_profiles
from .mappings import get_profile
from .image_names import IMAGE_EXTENSIONS, infer_image_name


@dataclass(frozen=True)
class FilePair:
    source: Path
    target: Path


def _key(path):
    return os.path.normcase(str(path.resolve()))


def plan_batch(patterns, source_format, *, target_dir=None, source_root=None,
               image_extension=None, create_missing=False, target_format=None, image_name=None):
    """Resolve every filename and reject collisions before writing anything."""
    if source_format not in ("dop", "xmp"):
        raise TransferError("Batch source format must be dop or xmp")
    target_format = target_format or ("xmp" if source_format == "dop" else "dop")
    if target_format not in ("dop", "xmp"):
        raise TransferError("Target format must be dop or xmp")
    if source_format == target_format and target_dir is None:
        raise TransferError("Same-format automatic pairing requires --target-dir (or an explicit target file)")
    if not patterns:
        raise TransferError("At least one source pattern is required")
    if source_root is not None and target_dir is None:
        raise TransferError("source_root requires target_dir")
    if image_extension:
        if (source_format, target_format) != ("xmp", "dop"):
            raise TransferError("image_extension is only used for XMP to DOP pairing")
        image_extension = "." + image_extension.lstrip(".")
        if not re.fullmatch(r"\.[A-Za-z0-9]+", image_extension):
            raise TransferError("image_extension must be a filename extension, e.g. .CR2")
    sources = {}
    for pattern in patterns:
        # Literal paths containing glob characters are accepted when they exist.
        matches = [pattern] if Path(pattern).is_file() else glob(str(pattern), recursive=True)
        files = [Path(p).absolute() for p in matches if Path(p).is_file()]
        if not files:
            raise TransferError(f"Source pattern matched no files: {pattern}")
        for path in files:
            if path.suffix.lower() != "." + source_format:
                raise TransferError(f"Expected a .{source_format} sidecar: {path}")
            sources.setdefault(_key(path), path)
    root = Path(source_root).resolve() if source_root is not None else None
    if image_name is not None and len(sources) != 1:
        raise TransferError('image_name requires exactly one source file')
    destination = Path(target_dir).absolute() if target_dir is not None else None
    pairs, targets = [], {}
    for key, path in sorted(sources.items()):
        folder = destination or path.parent
        if root is not None:
            try:
                folder = folder / path.resolve().relative_to(root).parent
            except ValueError as exc:
                raise TransferError(f"Source is outside source_root: {path}") from exc
        stem = path.stem
        if source_format == target_format:
            name = path.name
        elif source_format == "dop":
            image = Path(stem)
            name = (image.stem if image.suffix.lower() in IMAGE_EXTENSIONS else stem) + ".xmp"
        elif image_name is not None:
            name = infer_image_name(path, image_name=image_name)[0] + '.dop'
        elif image_extension:
            base = Path(stem).stem if Path(stem).suffix.lower() in IMAGE_EXTENSIONS else stem
            name = base + image_extension + ".dop"
        elif Path(stem).suffix.lower() in IMAGE_EXTENSIONS:
            name = stem + ".dop"
        else:
            existing = [p for p in folder.iterdir() if p.is_file() and
                        p.name.lower().endswith(".dop") and p.stem.rsplit(".", 1)[0].casefold() == stem.casefold()] if folder.is_dir() else []
            if len(existing) > 1:
                raise TransferError(f"Cannot uniquely pair {path.name} with a DOP; specify --image-extension, e.g. .CR2")
            name = existing[0].name if existing else infer_image_name(path)[0] + '.dop'
        target = folder / name
        target_key = _key(target)
        if target_key in sources or target_key in targets:
            raise TransferError(f"Multiple inputs would overwrite the same file: {target}")
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise TransferError(f"Destination must be a regular file: {target}")
        if not create_missing and not target.is_file():
            raise TransferError(f"Destination does not exist: {target}; use --create-missing")
        # Detect hard-linked aliases, not just identical path strings.
        if target.exists() and any(os.path.samefile(target, other) for other in sources.values()):
            raise TransferError(f"Destination aliases a source file: {target}")
        for previous in targets.values():
            if target.exists() and previous.exists() and os.path.samefile(target, previous):
                raise TransferError(f"Destinations alias the same file: {target}")
        targets[target_key] = target
        pairs.append(FilePair(path, target))
    return pairs


def transfer_batch(patterns, source_profile=None, target_profile=None, *, target_dir=None,
                   source_root=None, image_extension=None, continue_on_error=False,
                   direction=None, source_overrides=(), target_overrides=(), **options):
    """Return a report; writes are atomic per file, not across the whole batch."""
    from .transfer import _field_patterns
    # Materialize generators once, and reject malformed filters before any writes.
    for name in ('include', 'exclude'):
        options[name] = _field_patterns(options.get(name, ()), name)
    if isinstance(source_profile, str):
        source_profile = get_profile(source_profile, catalog=options.get('catalog'))
    if isinstance(target_profile, str):
        target_profile = get_profile(target_profile, catalog=options.get('catalog'))
    if direction is None:
        if source_profile is None:
            raise TransferError('direction is required when the batch source profile is automatic')
        target_format = target_profile.format if target_profile is not None else ('xmp' if source_profile.format == 'dop' else 'dop')
        direction = source_profile.format + '-to-' + target_format
    if direction not in ('dop-to-xmp', 'xmp-to-dop', 'dop-to-dop', 'xmp-to-xmp'):
        raise TransferError('Unsupported transfer direction')
    source_format, target_format = direction.split('-to-')
    if ((source_profile is not None and source_profile.format != source_format)
            or (target_profile is not None and target_profile.format != target_format)):
        raise TransferError('Explicit profile formats do not match the requested batch direction')
    pairs = plan_batch(patterns, source_format, target_dir=target_dir,
                       source_root=source_root, image_extension=image_extension,
                       create_missing=options.get("create_missing", False), target_format=target_format,
                       image_name=options.get('image_name'))
    if options.get('image_name') is not None and len(pairs) != 1:
        raise TransferError('image_name requires exactly one source file')
    report = {"files": [], "planned": len(pairs), "failed": 0, "written": 0,
              "dry_run": options.get("dry_run", False)}
    for pair in pairs:
        row = {"source": str(pair.source), "target": str(pair.target)}
        try:
            selected_source, selected_target, details = resolve_transfer_profiles(
                pair.source, pair.target, source_profile, target_profile,
                source_overrides=source_overrides, target_overrides=target_overrides,
                catalog=options.get('catalog'), create_missing=options.get('create_missing', False), direction=direction)
            row.update(details)
            if options.get("create_missing") and not options.get("dry_run"):
                pair.target.parent.mkdir(parents=True, exist_ok=True)
            result = transfer_files(pair.source, pair.target, selected_source, selected_target, **options)
            result.profile_info.update(details)
            row.update(status="ok", **result.to_dict())
            report["written"] += int(result.written)
        except (ValueError, KeyError, OSError) as exc:
            row.update(status="error", error=str(exc))
            report["failed"] += 1
        report["files"].append(row)
        if row["status"] == "error" and not continue_on_error:
            break
    report["not_processed"] = len(pairs) - len(report["files"])
    return report

"""Conservative image filename inference for new DOP sidecars."""
from pathlib import Path

from . import xmp
from .transfer import TransferError

IMAGE_EXTENSIONS = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".raf", ".orf", ".rw2",
                    ".pef", ".srw", ".jpg", ".jpeg", ".tif", ".tiff", ".png", ".heic"}


def _filename(value):
    if (not isinstance(value, str) or not value or value in ('.', '..')
            or any(c in value for c in '/\\:<>|?*"') or any(ord(c) < 32 for c in value)):
        raise TransferError('Invalid image filename; use --image-name with a filename, not a path')
    return value


def infer_image_name(source, *, target=None, image_name=None, packet=None):
    """Return (filename, evidence). Explicit names beat filename conventions.

    XMP filename hints must agree. Adjacent images are used only when there are
    no usable XMP hints, and must have the same stem as the source sidecar.
    """
    source = Path(source)

    def result(name, method, evidence):
        return _filename(name), {'method': method, 'image_name': name, 'evidence': evidence}

    if image_name is not None:
        return result(image_name, 'explicit', [image_name])
    if target is not None:
        target = Path(target)
        if target.suffix.lower() == '.dop' and Path(target.stem).suffix:
            return result(target.stem, 'target-filename', [target.name])
    if Path(source.stem).suffix.lower() in IMAGE_EXTENSIONS:
        return result(source.stem, 'source-filename', [source.name])
    hints = []
    if source.suffix.lower() == '.xmp':
        packet = packet if packet is not None else xmp.load(source)
        for namespace, field, label in (
            (xmp.CAMERA_RAW, 'RawFileName', 'crs:RawFileName'),
            (xmp.XMP_MM, 'PreservedFileName', 'xmpMM:PreservedFileName'),
        ):
            if not packet.does_property_exist(namespace, field):
                continue
            value = packet.get_property(namespace, field)
            if value is not None:
                _filename(value)
                if Path(value).suffix.lower() not in IMAGE_EXTENSIONS:
                    raise TransferError(f'{label} does not name a supported image; use --image-name')
                hints.append((label, value))
    if hints:
        if len({name.casefold() for _, name in hints}) != 1:
            raise TransferError('Conflicting image names in XMP; use --image-name: ' + repr(hints))
        return result(hints[0][1], 'xmp-metadata', [f'{key}={value}' for key, value in hints])
    images = sorted(p for p in source.parent.iterdir() if p.is_file()
                    and p.suffix.lower() in IMAGE_EXTENSIONS and p.stem.casefold() == source.stem.casefold())
    if len(images) == 1:
        return result(images[0].name, 'adjacent-image', [images[0].name])
    if images:
        raise TransferError('Multiple adjacent images match; use --image-name: ' + ', '.join(p.name for p in images))
    raise TransferError('Cannot infer the image filename from XMP or adjacent images; use --image-name')

"""In-memory creation of new sidecars; existing-file updates are separate APIs."""
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import dop, xmp
from .mappings import MappingProfile, get_profile
from .properties import PropertyAccess, PropertyError, set_properties
from .transfer import _create_dop, _validate_profile


@dataclass(frozen=True)
class Sidecar:
    """A new document and its effective profile; document contents remain mutable.

    created_at records this construction, not a filesystem creation timestamp.
    Retain profile when applying further property edits to document.
    """

    profile: MappingProfile
    document: dop.Document | xmp.XmlPacket
    image_name: str
    scanned_at: datetime
    created_at: datetime
    warnings: tuple[str, ...] = ()


def _profile(profile, catalog=None):
    if isinstance(profile, str):
        return get_profile(profile, catalog=catalog)
    if not isinstance(profile, MappingProfile):
        raise TypeError('profile must be a bundled profile ID or MappingProfile')
    from .mappings import get_catalog
    return _validate_profile(profile, catalog or get_catalog())


def _image_name(value):
    if (not isinstance(value, str) or not value or value in ('.', '..')
            or '/' in value or '\\' in value or ':' in value
            or any(not (0x20 <= ord(c) <= 0xD7FF or 0xE000 <= ord(c) <= 0xFFFD
                        or 0x10000 <= ord(c) <= 0x10FFFF) for c in value)):
        raise ValueError('image_name must be a non-empty filename without directories or invalid XML characters')
    if not Path(value).suffix or not Path(value).stem:
        raise ValueError('image_name must include an image extension')
    if Path(value).suffix.lower() in ('.xmp', '.dop'):
        raise ValueError('image_name must name an image, not a sidecar')
    return value


def _aware(value, name):
    if not isinstance(value, datetime):
        raise TypeError(f'{name} must be a timezone-aware datetime')
    offset = value.utcoffset()
    if offset is None:
        raise ValueError(f'{name} must include a timezone')
    # XMP dates use minute-resolution UTC offsets; never silently truncate one.
    if offset.total_seconds() % 60:
        raise ValueError(f'{name} timezone offset must be a whole number of minutes')
    return value


def _iso(value):
    return value.isoformat().replace('+00:00', 'Z')


def _now():
    return datetime.now(timezone.utc)


def _check_creation_fields(document, profile, properties, catalog):
    """Reject overrides that would collide with constructor-owned fields."""
    access = PropertyAccess(document, profile, catalog=catalog)
    item = ('Sidecar', 'Source', 'Items', '*')
    reserved_dop = [('Sidecar', key) for key in ('Date', 'Software', 'Version')]
    reserved_dop += [('Sidecar', 'Source', 'Uuid')]
    reserved_dop += [item + (key,) for key in ('Name', 'Uuid', 'ShotDate', 'CreationDate', 'ModificationDate')]
    reserved_dop += [item + ('Settings', 'Version')]
    for field_id in properties:
        access.capabilities(field_id)  # Keep the existing unknown/unsupported policy.
        for prop in profile.field(field_id).properties:
            if profile.format == 'xmp':
                prefix, name = prop.path[0].split(':', 1)
                reserved = (profile.namespace(prefix), name) in {
                    (xmp.XMP_NS, 'CreateDate'), (xmp.XMP_NS, 'MetadataDate'),
                    (xmp.RDF, 'about'),
                }
            else:
                reserved = any(prop.path[:len(path)] == path or path[:len(prop.path)] == prop.path
                               for path in reserved_dop)
            if reserved:
                raise PropertyError(f'{field_id}: storage path is reserved by create_sidecar')


def create_sidecar(profile: MappingProfile | str, *, image_name: str,
                   scanned_at: datetime, properties: Mapping[str, Any] | None = None,
                   catalog=None) -> Sidecar:
    """Create a new document in memory, applying canonical properties strictly.

    scanned_at is digital capture time, never an inferred historical IPTC date.
    No image/sidecar path is opened, checked or written. Existing sidecars must be updated via
    set_properties/set_file instead. Lists/structures are passed unchanged to
    the existing codecs, which reject unsupported values rather than flattening.
    """
    selected = _profile(profile, catalog)
    image_name = _image_name(image_name)
    scanned_at = _aware(scanned_at, 'scanned_at')
    if properties is not None and not isinstance(properties, Mapping):
        raise TypeError('properties must be a mapping of canonical IDs to values')
    if selected.format == 'dop':
        if (selected.application != 'DxO PhotoLab' or selected.versions != ('10.4',)
                or selected.format_versions != ('21.0',)):
            raise ValueError('New DOP sidecars require the supported PhotoLab 10.4 / 21.0 schema')
        document = _create_dop(selected, image_name)
    else:
        document = xmp.loads()
        subject = document.rdf.getElementsByTagNameNS(xmp.RDF, 'Description')[0]
        subject.setAttributeNS(xmp.RDF, 'rdf:about', image_name)
    values = properties if properties is not None else {}
    _check_creation_fields(document, selected, values, catalog)
    result = set_properties(document, selected, values, catalog=catalog)
    document = result.document
    created_at = _now()
    if selected.format == 'dop':
        item = document['Sidecar']['Source']['Items'].sequence()[0]
        item['Name'] = image_name
        item['ShotDate'] = _iso(scanned_at)
        item['CreationDate'] = _iso(created_at)
        item['ModificationDate'] = _iso(created_at)
        document['Sidecar']['Date'] = _iso(created_at)
    else:
        document.set_property(xmp.XMP_NS, 'CreateDate', _iso(scanned_at))
        document.set_property(xmp.XMP_NS, 'MetadataDate', _iso(created_at))
    return Sidecar(selected, document, image_name, scanned_at, created_at, tuple(result.warnings))


def serialize_sidecar(sidecar: Sidecar) -> str:
    """Serialize to Unicode text without writing or changing timestamps.

    Encode as UTF-8 for a caller-owned atomic/multi-output write workflow.
    """
    if not isinstance(sidecar, Sidecar):
        raise TypeError('sidecar must be a Sidecar returned by create_sidecar')
    if sidecar.profile.format == 'dop' and isinstance(sidecar.document, dop.Document):
        return dop.dumps(sidecar.document)
    if sidecar.profile.format == 'xmp' and isinstance(sidecar.document, xmp.XmlPacket):
        return xmp.dumps(sidecar.document)
    raise TypeError('Sidecar document does not match its profile format')


def sidecar_path(image_path: str | Path, profile: MappingProfile | str, *, catalog=None) -> Path:
    """Derive a sibling path, without filesystem access or collision resolution."""
    selected = _profile(profile, catalog)
    path = Path(image_path)
    _image_name(path.name)
    return path.with_suffix('.xmp') if selected.format == 'xmp' else path.with_name(path.name + '.dop')

"""XMP sidecars using Python standard-library XML.

The convenience functions here map Rating and Label; profile-driven IPTC transfer lives in sidecar_tools.transfer. Missing values are skipped, not deleted.
Existing packets can be updated without replacing unrelated XMP properties.
"""

from typing import Protocol
from pathlib import Path

from ..metadata import Metadata
from ._xml import XmlPacket
from ._namespaces import (XML, XMLNS, XMP_META, RDF, DC, XMP, XMP_NS, XMP_RIGHTS,
                          XMP_MM, PHOTOSHOP, TIFF, EXIF, EXIF_AUX, IPTC_CORE,
                          IPTC_EXT, PLUS, LIGHTROOM, LIGHTCRAFT, CAMERA_RAW, RESOURCE_EVENT,
                          NAMESPACES)
from ._namespaces import __all__ as _namespace_exports

__all__ = ["XmlPacket", "XmpPacket",
           "load", "loads", "dump", "dumps", "read_metadata", "write_metadata",
           *_namespace_exports]


class XmpPacket(Protocol):
    def does_property_exist(self, schema_ns: str, prop_name: str) -> bool: ...
    def get_property(self, schema_ns: str, prop_name: str) -> str: ...
    def set_property(self, schema_ns: str, prop_name: str, prop_value: str) -> object: ...
    def serialize_to_str(self) -> str: ...


def loads(source: str = "") -> XmlPacket:
    """Parse XMP XML or create a new packet using the standard library."""
    return XmlPacket(source)


def load(path: str | Path) -> XmlPacket:
    """Read a UTF-8 XMP sidecar, accepting an optional UTF-8 BOM."""
    text = Path(path).read_text(encoding="utf-8-sig")
    if not text.strip():
        raise ValueError("An empty file is not an XMP sidecar; use loads() to create a new packet")
    return loads(text)


def dump(packet: XmpPacket, path: str | Path) -> None:
    """Serialize fully before writing a UTF-8 sidecar.

    Use transfer_files for atomic profile-driven metadata updates.
    """
    text = dumps(packet)
    Path(path).write_text(text, encoding="utf-8", newline="")


def dumps(packet: XmpPacket) -> str:
    return packet.serialize_to_str()


def read_metadata(packet: XmpPacket) -> Metadata:
    rating = None
    if packet.does_property_exist(XMP_NS, "Rating"):
        raw = packet.get_property(XMP_NS, "Rating")
        try:
            rating = int(raw)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Invalid XMP rating: {raw!r}") from exc
    label = packet.get_property(XMP_NS, "Label") if packet.does_property_exist(XMP_NS, "Label") else None
    # XMP -1 (rejected) is intentionally refused: no verified DOP equivalent.
    return Metadata(rating=rating, color_label=label)


def write_metadata(packet: XmpPacket, metadata: Metadata) -> None:
    """Write rating/label and refresh edit timestamps only when values change."""
    from .._xmp_changes import validate_timestamps, mark_modified
    updates = {}
    if metadata.rating is not None:
        updates['Rating'] = str(metadata.rating)
    if metadata.color_label is not None:
        updates['Label'] = metadata.color_label
    if not any(not packet.does_property_exist(XMP_NS, key) or packet.get_property(XMP_NS, key) != value
               for key, value in updates.items()):
        return
    validate_timestamps(packet)
    for key, value in updates.items():
        packet.set_property(XMP_NS, key, value)
    mark_modified(packet)

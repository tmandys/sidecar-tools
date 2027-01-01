# Standalone XMP library

`sidecar_tools.xmp` reads, creates and edits XMP sidecar documents independently
of DOP, PhotoLab profiles and the transfer engine. Its implementation uses
Python's standard-library XML DOM. No third-party packages, image libraries,
Exempi or Cygwin are required.

```python
from sidecar_tools import xmp

packet = xmp.loads()  # new document; xmp.load("Photo.xmp") reads an existing one
packet.set_localized_text(xmp.DC, "title", "", "x-default", "Horse and rider")
packet.set_localized_text(xmp.DC, "title", "", "cs", "Kůň a jezdec")
packet.set_property(xmp.PHOTOSHOP, "Source", "negative film 35mm")
xmp.dump(packet, "Photo.xmp")
```

## Namespaces

Namespace definitions are part of this library and exported directly from
`sidecar_tools.xmp`. Callers do not need to repeat URI strings:

| Constants | Vocabulary |
| --- | --- |
| `xmp.DC` | Dublin Core |
| `xmp.XMP`, `xmp.XMP_RIGHTS`, `xmp.XMP_MM` | XMP basic, rights and media management |
| `xmp.PHOTOSHOP`, `xmp.TIFF`, `xmp.EXIF`, `xmp.EXIF_AUX` | Image metadata |
| `xmp.IPTC_CORE`, `xmp.IPTC_EXT`, `xmp.PLUS` | IPTC and PLUS |
| `xmp.LIGHTROOM`, `xmp.CAMERA_RAW` | Adobe application vocabularies |
| `xmp.RESOURCE_EVENT` | XMP resource-event structure |
| `xmp.XMP_META`, `xmp.RDF`, `xmp.XML`, `xmp.XMLNS` | XML/XMP infrastructure |

The values are plain URI strings, usable throughout the XMP API. `xmp.XMP_NS` remains
an alias for `xmp.XMP`. `xmp.NAMESPACES` is a read-only prefix-to-URI mapping.
The XML backend automatically uses conventional prefixes such as `dc`,
`photoshop` and `Iptc4xmpCore` when creating nodes, declaring only namespaces it
needs. Existing declarations are preserved; a conflicting prefix is disambiguated.
Custom namespace URIs remain supported through `register_namespace`.

A vocabulary constant does not imply that every property in that vocabulary can
be transferred to DxO; application support still belongs to the mapping profiles.

## Public interface

- `loads(text="")`: parse XML text, or create a new document.
- `dumps(packet)`: serialize to a Unicode string.
- `load(path)`: read a UTF-8 file, accepting a UTF-8 BOM.
  Missing, empty and malformed files fail instead of creating a new document.
- `dump(packet, path)`: serialize before writing a UTF-8 file. This is a basic
  file writer; use `transfer_files` for atomic profile-driven updates.
- `XmlPacket`: the concrete standard-library implementation.
- `XmpPacket`: the common minimal typing protocol used by the convenience APIs.
- `read_metadata` / `write_metadata`: rating/label convenience functions.

The packet API supports literal properties, nested structure members, `Bag` and
`Seq` arrays, and language alternatives. Use `register_namespace(uri, prefix)` to
obtain an unambiguous prefix for qualified member paths. Ordinary scalar properties
can be addressed using the namespace URI and an unqualified local name.

```python
packet = xmp.load("Photo.xmp")
packet.set_property(xmp.PHOTOSHOP, "Instructions", "Digitized from a film negative")
packet.append_array_item(
    xmp.DC, "creator", "Alice",
    array_options={"prop_value_is_array": True, "prop_array_is_ordered": True},
)
print(packet.get_localized_text(xmp.DC, "title", "", "cs"))
print(packet.does_property_exist(xmp.PHOTOSHOP, "Instructions"))
packet.delete_property(xmp.PHOTOSHOP, "Instructions")
xmp.dump(packet, "Photo.xmp")
```

Edits preserve unknown XML subtrees, namespace declarations, qualifiers on edited
literal nodes, comments and packet processing instructions. Unrelated languages
are not synchronized with `x-default`. Serialization may change XML formatting;
byte-identical editing is not promised. The transfer engine avoids writing no-op
updates altogether.

The Python backend also creates arrays of structures. Append a structure to get
its one-based index, then populate its members using indexed paths. Nested arrays
and language alternatives use the same paths:

```python
packet = xmp.loads()
prefix = packet.register_namespace(xmp.IPTC_EXT, "Iptc4xmpExt")
index = packet.append_array_struct_item(xmp.IPTC_EXT, "LocationShown")
packet.set_property(xmp.IPTC_EXT, f"LocationShown[{index}]/{prefix}City", "Praha")
```

`append_array_struct_item` is specific to `XmlPacket`; it accepts the same
`array_options` as `append_array_item` for choosing Bag or Seq. Indexed writes
require an existing item; they do not silently create missing array members.

`tests/test_lightroom_xmp_creation.py` recreates every metadata property in
`tests/fixtures/lightroom/6/*.xmp` from an empty packet through these APIs, writes
a new file, reloads it and compares its metadata with the reference. This includes
EXIF, IPTC Extension, PLUS, history and nested structures. Comparison preserves
sequence order and language tags but allows equivalent attribute/element forms,
namespace declaration placement and whitespace. The Adobe `x:xmptk` producer
identifier is not metadata and is not copied into newly authored packets.

This is a focused XMP sidecar implementation, not a complete RDF engine or a full
Adobe SDK replacement. It does not read or modify embedded JPEG/TIFF metadata,
normalize aliases, perform RDF inference or convert development presets. DTDs,
ambiguous property representations and unsupported edited value shapes are rejected.

## Package organization

The distribution and CLI are named `sidecar-tools`; the Python package is
`sidecar_tools`. `sidecar_tools.dop` is a separate parser package. Application
adapters, profiles and transfer policies live outside both document libraries.

The old `dxo-tools` distribution/command and `dxo_tools` imports have been renamed;
update callers to the new names. The checkout directory can keep its existing name.

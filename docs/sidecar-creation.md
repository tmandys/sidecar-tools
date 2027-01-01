# Creating new sidecars in memory

Available since sidecar-tools 0.1.1. All APIs use the standard-library Python
backend, with no lxml, Exempi or image-file dependency.

```python
from datetime import datetime
from pathlib import Path
from sidecar_tools import create_sidecar, serialize_sidecar, sidecar_path

raw_path = Path('/scans/Photo.CR3')
capture_timestamp = datetime.fromisoformat('2027-01-01T10:15:30.123456+01:00')
values = {'iptc.title': 'Film scan', 'photo.orientation': 8,
          'development.invert': True, 'development.bw': True}

sidecar = create_sidecar('photolab-10.4', image_name=raw_path.name,
                         scanned_at=capture_timestamp, properties=values)
destination = sidecar_path(raw_path, sidecar.profile)
content = serialize_sidecar(sidecar)  # str; encode('utf-8') before a binary write
```

## API

- `create_sidecar(profile, *, image_name, scanned_at, properties=None, catalog=None)
  -> Sidecar`: create a **new** document, applying the existing canonical property
  API. `profile` accepts a bundled ID or a `MappingProfile`, including user
  overrides. The profile selects DOP or XMP; no format argument is needed.
- `serialize_sidecar(sidecar) -> str`: serialize without writing, generating new
  UUIDs or changing timestamps. Repeated serialization of an unchanged object is
  identical. Encode with UTF-8 for output.
- `sidecar_path(image_path, profile, *, catalog=None) -> pathlib.Path`: derive a
  sibling filename without checking or reading the filesystem.

Import these names and the `Sidecar` dataclass either from `sidecar_tools` or
`sidecar_tools.sidecars`. `Sidecar` contains `profile`, `document`, `image_name`,
`scanned_at`, `created_at` and a tuple of `warnings`. The wrapper is frozen, but
the underlying document is mutable. Its profile and document can be passed to
`PropertyAccess` for further edits. `created_at` records construction in memory;
it is not a filesystem creation time and does not change on subsequent edits.

`image_name` must be a basename with an extension, not a directory or an existing
sidecar name. Unicode, spaces, ampersands and quotes are preserved and escaped
by the serializers. Separators, colons, control characters and invalid XML code
points are rejected. This validates interchange data, not every platform's
filesystem naming rules: e.g. quotes are legal in a Linux filename but not Windows.
The source image need not exist and its pixels/metadata are never read.

For XMP the name becomes the literal `rdf:about` attribute of the new RDF subject
(XML escaping is applied; it is not percent-encoded). DOP uses the selected source
item's `Name`. New DOP documents include fresh source/item UUIDs, the profile's
software and sidecar versions, an IPTC table and `Settings.Version="21.3"`.
Only the supported PhotoLab 10.4 / sidecar 21.0 creation schema is accepted;
unknown DOP versions are not guessed.

## Time semantics

`scanned_at` is a timezone-aware Python `datetime` describing **digital capture**,
not the date when the historical photograph was originally taken. Naive values,
strings and timezone offsets containing seconds are rejected. The supplied UTC
offset and microseconds are retained; UTC is serialized as `Z`. A timezone's
name and future DST rules are not stored, only the offset at capture time.

| Field | Initial value and meaning |
| --- | --- |
| XMP `xmp:CreateDate` | `scanned_at`: creation/digitization of the digital image resource, not creation of the XMP file. |
| XMP `xmp:MetadataDate` | Current UTC time when construction finishes: creation of this metadata packet. Later semantic edits update this field only when content changes. |
| XMP `xmp:ModifyDate` | Not automatically written: creating a sidecar does not modify the image resource. |
| XMP `exif:DateTimeOriginal`, `photoshop:DateCreated` / IPTC `dateCreated` | Never inferred from `scanned_at`. Historical dates require an explicit supported property mapping. |
| DOP item `ShotDate` | `scanned_at`: capture of the scanned image. This is separate from historical IPTC information. |
| DOP item `CreationDate`, `ModificationDate`, `Sidecar.Date` | One current UTC timestamp for construction of the new sidecar/item. Later semantic edits retain CreationDate/UUIDs and refresh ModificationDate and Sidecar.Date. |
| `Sidecar.created_at` | The same initial UTC construction timestamp, retained in the Python wrapper. XMP has no additional invented sidecar-file creation property. |

This follows Adobe's definition of [xmp:CreateDate](https://developer.adobe.com/xmp/docs/xmp-namespaces/xmp/)
as creation of the resource, and the EXIF mapping of
[digitization time to xmp:CreateDate](https://developer.adobe.com/xmp/docs/xmp-namespaces/exif/).
The DOP ShotDate representation is based on the PhotoLab fixture; application
reopening of every scan/historical-date combination remains a separate check.
No filesystem timestamp is set, and no existing date is read or overwritten.

## Properties and errors

Values are passed unchanged to `set_properties`, including its validation,
profile access rules and overrides. There is no implicit joining, stringification
or flattening of arrays/structures. A value unsupported by its existing codec
raises an error. For example, the current singleton creator mapping does not
accept an arbitrary list of creators. The current bundled `iptc.dateCreated`
binding is preserve-only in XMP, and is not mapped in DOP: passing it raises an
error unless an explicit suitable mapping override is provided. It is never
silently replaced with the scan date.

Properties targeting constructor-owned identity/time fields are rejected,
including redirected user overrides, rather than silently overwritten. Existing
property errors (`PropertyError`, `UnsupportedPropertyError`, `MappingProfileError`)
propagate; invalid constructor arguments raise `TypeError` or `ValueError`.
No partially created object is returned on failure and the caller's mapping
and values are not mutated.

Known orientation, invert and BW operations work for PhotoLab and Lightroom.
Lightcraft supports its mapped metadata and selection flag, but BW/invert JSON
recipes remain unsupported and raise errors. New Lightcraft-targeted XMP does
not invent `lc:settings` or claim that Lightcraft produced it. Retain its explicit
profile for later edits when automatic detection lacks that marker.

## Planning multiple outputs without format branches

```python
def prepare_sidecars(raw_path, scanned_at, values, profiles):
    raw_path = Path(raw_path)
    planned = {}
    for profile in profiles:
        destination = sidecar_path(raw_path, profile)
        if destination in planned:
            raise ValueError(f'Profiles collide at {destination}')
        if destination.exists():
            raise FileExistsError(destination)
        sidecar = create_sidecar(profile, image_name=raw_path.name,
                                 scanned_at=scanned_at, properties=values)
        planned[destination] = serialize_sidecar(sidecar).encode('utf-8')
    return planned
```

The example returns fully validated content before any write. The caller retains
its own safe multi-output writer, including a final check for files created after
planning and any necessary rollback. Path equality here catches two XMP profiles
for the same image. Applications combining multiple input paths must also apply
their filesystem's case/alias collision rules.

`Photo.CR3` produces `Photo.xmp` for both Lightroom and Lightcraft, and
`Photo.CR3.dop` for PhotoLab. `Photo.CR2` and `Photo.CR3` also collide at `Photo.xmp`.
The helper does not append profile suffixes to resolve collisions silently.

**Do not use creation to update an existing sidecar.** Load and update its existing
document through `set_properties`/`set_file` or the transfer APIs. Those operations
preserve unrelated properties.

## API cleanup in 0.1.1

New documents use `create_sidecar` for every profile. The former public
`transfer.create_dop` is now internal and its development keyword arguments have
been removed; pass canonical IDs in `properties` instead. Low-level format APIs
remain under `dop` and `xmp`: use `from sidecar_tools import dop`, then
`dop.load`, `dop.loads`, `dop.dump`, or `dop.dumps`. The old package-root DOP
aliases (`Document`, `Table`, `Entry`, `DopSyntaxError` and load/dump functions)
are removed. The optional native XMP implementation and the `xmp` installation extra are
removed. Omit the former `backend` keyword and `--backend` CLI option; every XMP
operation now uses the standard library. JSON reports no longer include a
`backend` field.

## Installing on Raspberry Pi

Copy `sidecar_tools-0.1.1-py3-none-any.whl` from `dist/` to the RPi and install it
with the interpreter used by the application/service:

```sh
/path/to/venv/bin/python -m pip install --no-index --no-deps --upgrade ./sidecar_tools-0.1.1-py3-none-any.whl
/path/to/venv/bin/python -c "import sidecar_tools; from sidecar_tools import create_sidecar; print(sidecar_tools.__version__, sidecar_tools.__file__)"
```

Requires Python 3.10+. There are no runtime dependencies. Pin the consuming application's
dependency to `sidecar-tools==0.1.1` when migrating; no PyPI/GitHub release upload
is implied by a local build. Integration changes belong in the consuming project.

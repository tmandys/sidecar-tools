# Directional DOP/XMP transfer

Install `sidecar-tools`; XMP uses Python standard-library XML with no third-party dependencies.

Writing IPTC into a DOP does not guarantee PhotoLab will display it from that
file. PhotoLab stores redundant metadata in DOP, XMP and its database; its
[official guide](https://userguides.dxo.com/en/photolab/menus-preferences-and-functions)
states that metadata is read from XMP. For RAW interoperability, retain the
matching XMP and use File > Metadata > Read from Image when necessary. Catalog
state and synchronization settings affect loading. Testing with both sidecars
present does not establish that IPTC was imported from DOP alone.

Manual PhotoLab 10.4 verification on 2027-01-01 confirmed this distinction:
variant 23 (RAW + DOP) displayed no IPTC, while variant 24 (RAW + DOP + XMP)
displayed all IPTC fields. Both DOPs contained all 30 mapped fields. This result
only establishes that the tested minimal DOP did not populate IPTC on its own;
it does not rule out DOP loading with a fuller structure or different master /
virtual-copy and catalog state. A subsequent user comparison reported different
behavior for a complete PhotoLab-generated DOP. Controls 25–28 isolate IPTC
values, Settings content and the remaining document structure. The user subsequently
reported that all four controls displayed IPTC, including the exact generated
minimal DOP in variant 28. No missing DOP structure was established. Database/cache
state is a plausible explanation; UUID-based association is not yet isolated.
Do not treat the earlier 23/24 result as proof that XMP is always required or
regenerate existing UUIDs automatically to work around application state.

Actual DOP changes refresh the edited item's `ModificationDate` and the enclosing
`Sidecar.Date` using the current UTC time. `CreationDate`, source/item UUIDs and
other items' modification times are preserved. No-op or fully filtered transfers
leave timestamps unchanged. Dry runs update only the returned preview document,
not the disk file. Timestamp refresh does not guarantee that PhotoLab reloads an
already cached image; application reload/synchronization behavior remains separate.

Actual XMP changes refresh `xmp:MetadataDate` in UTC. `xmp:CreateDate`,
`xmp:ModifyDate` and EXIF capture dates are preserved because the image itself is
not modified. MetadataDate may be an attribute or an element; the existing
representation is updated without creating a duplicate. Missing MetadataDate is
created on the first semantic edit. A no-op transfer leaves all dates unchanged.
This timestamp is generated for the destination edit, not copied from the source.
Property filters do not disable automatic edit-time bookkeeping; a fully excluded
transfer without explicit destination edits remains a no-op.

```shell
sidecar-tools transfer dop-to-xmp Photo.CR2.dop Photo.xmp --create-missing --dry-run --format json
sidecar-tools transfer dop-to-xmp Photo.CR2.dop Photo.xmp --create-missing
sidecar-tools transfer xmp-to-dop Photo.xmp Photo.CR2.dop
sidecar-tools transfer dop-to-xmp Photo.CR2.dop Photo.xmp --delete-missing
sidecar-tools transfer dop-to-xmp "photos/**/*.dop" --create-missing
sidecar-tools transfer dop-to-dop "photos/**/*.dop" --target-dir exported --source-root photos --create-missing
sidecar-tools transfer xmp-to-xmp "photos/*.xmp" --target-dir exported --create-missing
```

Use `--target FILE` for an exact destination with one literal source, or keep the
legacy `transfer DIRECTION SOURCE TARGET` spelling. Exact destinations retain the
single-file JSON report. Without an exact destination, filenames are derived and
the JSON report contains `files` and batch totals, even for one source.

For same-format automatic pairing, `--target-dir` is required and original
filenames are retained. The whole selection is checked for collisions and aliases
before writing. Explicit source/target paths must also refer to different files.
For two literal paths of the same format, the legacy positional spelling means
SOURCE TARGET; use `--target-dir` to treat both paths as sources. `--target` cannot be mixed
with `--target-dir`, `--source-root` or `--image-extension`.

Source and destination profiles are detected independently from each file.
`--source-profile` and `--target-profile` override detection on their respective
sides. An existing destination uses its own metadata, not the source profile.
With `--create-missing`, a new destination uses the unique general profile for
its filename extension. The selected formats must match the requested direction.
All four directions (`dop-to-xmp`, `xmp-to-dop`, `dop-to-dop`, `xmp-to-xmp`)
support globs. Same-format transfers copy supported selected properties, not the
whole sidecar or unknown source settings. Canonical property access and direct file edits are described in
[the property API](properties.md).
DOP Software and sidecar Version must match its profile. `lc:settings` selects
`lightcraft-0.14` before any retained Lightroom history. This identifies Lightcraft,
not an exact release; 0.14 is the fixture-tested profile. Lightcraft maps `lc:flag`
to `photo.selection` (`pick`, `reject`, `none`), independently of star rating.
Its JSON development settings are preserved, not converted. New/unmarked XMP
still uses the general Lightroom profile unless explicitly overridden.
Automatic XMP selection otherwise
uses application markers; unmarked XMP uses a reported format default only when
unambiguous. Unknown or conflicting markers require an explicit profile. Explicit
XMP selection is allowed across editors, subject to codec validation. No
nearest-version fallback occurs. See [selection rules](properties.md#automatic-profile-selection).

JSON reports include `source_profile`, `target_profile`,
`source_profile_selection`, `target_profile_selection` and the applied override
lists. The table output also shows selected profiles and selection methods.

| Option | Default and behavior |
| --- | --- |
| `--delete-missing` | Off. Remove destination values only when the corresponding source field is absent and both bindings are enabled and supported. |
| `--create-missing` | Off: destinations must exist. Allow creating destination sidecars. Sources must always exist. Exact targets require existing parent directories; automatic pairing creates needed output directories except in dry runs. |
| `--dry-run` | Off. Validate the full conversion and serialization, report changes, write nothing. |
| `--source-override`, `--target-override` | Repeatable JSON override paths, applied in order. |
| `--item-index` | Zero. Select one DOP item, including virtual copies; other items are preserved. |
| `--image-name` | Explicit image filename for a new DOP. Otherwise infer from sidecar filenames, XMP filename properties or a uniquely matching image beside the source. Existing DOP item names are preserved. |
| `--format json` | Structured changes, before/after values, skipped fields, warnings and override provenance. |
| `--invert`, `--no-invert` | Unset by default. Explicitly replace the destination master tone curve with a linear negative or positive curve; see [recipe effects](properties.md#development-recipe-effects). |
| `--bw`, `--no-bw` | Unset by default. Set destination saturation to -100 or reset to 0, independently of inversion. DOP also resets master hue to 0 and enables HSL and colour grading. |
| `--set ID=JSON` | Repeatable explicit destination values, applied after mapped conversion. `--invert` and `--bw` are convenience aliases for development IDs. |

`created` means the target did not exist and would be created, including previews.
`written` reports whether a file was actually written.

## Preservation and conversion rules

The explicit direction chooses source values over existing destination values.
All 30 established IPTC bindings plus rating, label and TIFF orientation are implemented. The engine
joins profiles by stable field ID; overrides can disable bindings, redirect paths,
change supported codecs and impose storage constraints. Unsupported codecs on
active bindings fail instead of silently ignoring configuration mistakes.
Unverified and preserve-only bindings are skipped.
Known BW and master-curve inversion settings are also transferred. Ambiguous
source development recipes are skipped with warnings, preserving their targets;
missing recipes are preserved even with `--delete-missing`. Ordinary malformed
metadata still aborts the transfer. See [recognized recipes](properties.md#missing-values-and-failures).

```shell
sidecar-tools transfer dop-to-xmp Photo.CR2.dop Photo.xmp --target-override examples/overrides/lightroom-country-code.json --dry-run
```

That example requires two-character country codes and rejects other lengths;
it does not convert alpha-3 codes or establish a Lightroom limitation.

Unknown properties, IPTC Extension/PLUS structures, camera metadata, development
settings and unmapped fields remain in the destination, even with deletion enabled.
Explicit `--invert` / `--no-invert` and `--bw` / `--no-bw` additionally change the destination development
settings documented above; it is separate from metadata mapping.
Updating a contact member preserves its siblings. Preservation is semantic: an
edited XMP packet may be reformatted by the XML serializer. A no-op transfer leaves
the original destination bytes untouched.

Language alternatives transfer only `x-default`; other languages stay in XMP and
produce a warning. Deletion removes only `x-default`, preserving translations.
Distinct default and translated values are preserved.
A present source language array without `x-default` fails. Multi-value creator
sequences/category bags cannot be reduced to a DxO scalar: multiple source entries
or replacement of multiple destination entries with one value fail. Explicit
deletion of a mapped array is allowed. No delimiter guessing or truncation occurs.

Empty strings are present values, not deletion. DOP nil, malformed shapes and
empty files are rejected. Length and cardinality constraints from the effective
storage profiles are enforced; comprehensive semantic IPTC validation is separate.
GPS and keyword encodings remain unverified and are not transferred.
Orientation maps directly between DOP `Orientation` and XMP `tiff:Orientation`
as an integer from 1 to 8. This sets absolute orientation metadata; it does not
rotate pixels, combine relative rotations or transfer crops/straightening.
Rating supports 0–5; labels are literal strings without language/color translation.

## File handling and new sidecars

The complete plan is validated and applied to a clone before writing. Conversion
errors leave existing files intact. Writes use a temporary file in the destination
directory followed by atomic replacement. A newly appearing destination is not
overwritten during creation; existing bytes are rechecked before replacement.
This is not a cross-application lock: close editing applications during transfer.
Backups and automatic conflict resolution based on timestamps are not provided.

A new XMP contains only metadata available from DOP. It cannot recover XMP-only
fields absent from DOP. A new DOP is metadata-only, with basic sidecar/source/item
bookkeeping and `Settings.Version = "21.3"`, without a Base preset or development
Overrides unless explicitly requested. Manual PhotoLab 10.4 testing confirmed
that the minimal Settings envelope loads; files without it were not displayed.
This does not verify every transferred property or Lightroom reimport; retain
original files when checking interoperability.

## Python API

### Image filename inference

Creating a DOP needs its internal image `Name`, even with `--exclude '*'`.
Resolution uses the first available source in this order:

1. Explicit `--image-name` (Python `image_name`).
2. The image name in a qualified destination such as `Horse.CR2.dop`.
3. A qualified source filename such as `Horse.CR2.xmp`.
4. `crs:RawFileName` and/or `xmpMM:PreservedFileName` in XMP. If both are present,
   they must agree, ignoring case. Attributes and elements are supported.
5. Exactly one image with the source sidecar's stem in its directory, such as
   `Horse.CR2` beside `Horse.xmp`.

Conflicting hints, multiple matching images, invalid filename/path hints or no
evidence produce an error asking for `--image-name`. No image is opened or changed;
adjacent-image detection uses filenames only. A metadata hint can name an image
that is not currently present. This also means a historical PreservedFileName
may need an explicit override after a rename.

For example, the supplied Horse XMP names Horse.CR2, so this creates Horse.dop
with internal Name Horse.CR2 without an image-name option:

```powershell
sidecar-tools transfer xmp-to-dop tests/fixtures/lightroom/6/Horse.xmp Horse.dop --create-missing --exclude '*'
```

JSON reports for a newly created DOP include `image_name_selection` with the
resolved filename and its evidence. Image name inference is independent of
property include/exclude filters. It does not rename items in existing DOPs.

### Property filters

`transfer_documents`, `transfer_files` and `transfer_batch` accept `include` and
`exclude`: a glob string or an iterable of glob strings over canonical field IDs.
CLI `transfer` exposes repeatable `--include GLOB` / `--exclude GLOB`.

```powershell
sidecar-tools transfer dop-to-xmp Horse.CR2.dop Horse.xmp --include 'iptc.*' --exclude 'iptc.imageRating'
sidecar-tools transfer dop-to-xmp 'scans/*.dop' --include 'iptc.*' --include 'photo.colorLabel' --exclude 'iptc.struct.CreatorContactInfo.*' --create-missing
```

```python
result = transfer_files(source, target,
                        include=["iptc.*", "photo.colorLabel"],
                        exclude=["iptc.imageRating"])
```

- No include patterns means all otherwise supported fields. Multiple includes
  are combined with OR; excludes always win.
- Matching is case-sensitive, including on Windows. Glob syntax supports `*`,
  `?`, `[abc]` and `[!abc]`; dots are ordinary characters. These are not regexes.
- Filtering happens before decoding property values. Excluded and non-included
  destination fields are preserved even with `--delete-missing`. Recipe fields
  such as `development.*` use the same filter as metadata.
- JSON reports list `not-included` and `excluded` skip reasons. A pattern matching
  no IDs in the effective profiles produces a warning. A nonmatching include
  transfers nothing; it never falls back to all fields.
- Filters select what to copy from the source. Explicit destination `--set`,
  `--bw` and `--invert` operations still apply independently after transfer.
- Filters do not enable unsupported fields. Existing creation rules still apply:
  `--create-missing` may create a minimal target even when no fields are selected.

Quote CLI globs to prevent the shell from expanding them as filenames. Use
`--dry-run --format json` to review the selected changes before writing.

```python
from sidecar_tools.mappings import get_profile, load_override
from sidecar_tools.transfer import transfer_files

dxo = get_profile("photolab-10.4")
lr = get_profile("lightroom-6.14")
lr = load_override(lr, "my-lightroom-override.json")
result = transfer_files(
    "Photo.CR2.dop", "Photo.xmp", dxo, lr,
    create_missing=True, delete_missing=False, dry_run=True,
)
print(result.to_dict())
```

`transfer_documents(source, target, source_profile, target_profile, ...)` accepts
a parsed DOP document and an XMP packet in either order. It returns an
independent destination in `result.document`; neither input is modified. Both APIs
accept an explicit `catalog` for custom definitions. Use `load_profile` for custom
profile files in Python. `create_sidecar(profile, image_name=image_name, scanned_at=scanned_at)` creates an initial DOP.
Fixture tests exercise all mapped fields, preservation, overrides, deletion,
creation and failure behavior with both the production XML backend and a test
double. Run `python -m unittest discover -s tests -v` on Windows or Linux.

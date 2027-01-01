# Canonical property API

One catalog defines stable IDs for metadata and development operations. A
versioned application profile binds each ID to storage properties and a codec.
`SidecarAdapter` exposes the same `get_prop` / `set_prop` API for DOP and XMP.
The generic parsers still only handle document syntax.

Semantic DOP writes (`set_prop`, direct adapter write methods, bulk set and
transfer) refresh the selected item's `ModificationDate` and `Sidecar.Date` only
when its content changes. UUIDs and `CreationDate` are retained. The generic DOP
parser/serializer does not change timestamps itself. No-op writes preserve both
content and timestamps; file dry runs never write the preview timestamps to disk.

Semantic XMP writes refresh `xmp:MetadataDate` in UTC only when content changes.
They preserve `xmp:CreateDate`, `xmp:ModifyDate` and EXIF capture dates: these APIs
edit sidecar metadata, not image pixels or the image file. This also applies to
`xmp.write_metadata` and direct Lightroom adapter write methods. Low-level
`set_property` / XML parsing and serialization remain literal operations and do
not automatically alter timestamps. No-op and dry-run behavior matches DOP.
See the [Adobe XMP Basic namespace](https://developer.adobe.com/xmp/docs/xmp-namespaces/xmp/)
for the distinction between resource dates and the metadata modification date.

```python
from sidecar_tools.adapters import PhotoLab10, Lightroom6
from sidecar_tools.properties import ID_BW, ID_INVERT, ID_ORIENTATION, ID_LABEL

adapter = PhotoLab10(document)  # or Lightroom6(packet)
adapter.set_prop(ID_ORIENTATION, 8)
adapter.set_prop(ID_INVERT, True)
adapter.set_prop(ID_BW, True)
adapter.set_prop(ID_LABEL, "Red")
adapter.set_prop("iptc.description", "Scanned negative")

orientation = adapter.get_prop(ID_ORIENTATION, default=1)
description = adapter.get_prop("iptc.description")
print(adapter.prop_capabilities(ID_BW))  # frozenset({'read', 'write'})
is_bw = adapter.get_prop(ID_BW)  # bool, None if absent, or PropertyReadError
```

Constants are plain strings; callers can use either spelling:

| Constant | Canonical ID | Value |
| --- | --- | --- |
| `ID_ORIENTATION` | `photo.orientation` | TIFF integer 1–8 |
| `ID_INVERT` | `development.invert` | Boolean negative/positive master-curve intent |
| `ID_BW` | `development.bw` | Boolean desaturate/reset intent |
| `ID_RATING` | `iptc.imageRating` | Integer 0–5 |
| `ID_LABEL` | `photo.colorLabel` | Text |
| `ID_SELECTION` | `photo.selection` | `pick`, `reject`, `none` (PhotoLab DOP and Lightcraft XMP) |
| `ID_GPS_LATITUDE` | `photo.gpsLatitude` | Signed decimal degrees, −90 to +90 |
| `ID_GPS_LONGITUDE` | `photo.gpsLongitude` | Signed decimal degrees, −180 to +180 |
| `ID_GPS_ALTITUDE` | `photo.gpsAltitude` | Signed metres above/below sea level |

GPS get returns `Decimal`; set accepts finite `Decimal`, integer or float values.
CLI set accepts JSON numbers; decimal numbers are parsed without a binary-float
conversion. CLI JSON reports emit decimal values as strings to preserve precision.
Use Decimal in Python when exact decimal input matters. Same-format DOP transfer
preserves numeric precision; XMP uses degrees/minutes plus hemisphere and rational
altitude with a 0/1 reference. Both XMP degrees/minutes and degrees/minutes/seconds
are read. Repeating fractions are evaluated at a minimum of 50 decimal digits;
textual formatting need not round-trip byte-for-byte. Missing altitude reference
uses the EXIF default 0 and is reported as a warning. A reference without altitude
is an error. Deleting altitude removes both XMP altitude properties.

```powershell
sidecar-tools transfer xmp-to-dop Horse.xmp Horse.CR2.dop --create-missing --include 'photo.gps*'
sidecar-tools set Horse.CR2.dop --set photo.gpsLatitude=49.3166667 --set photo.gpsLongitude=14.2333333 --set photo.gpsAltitude=499
```

PhotoLab 10.4 selection uses `ShouldProcess`: `pick` = 0, `reject` = 1,
`none` = 2, verified by manual application tests. Missing selection returns the
default; explicit `none` returns the string `"none"`. Other stored values raise
`PropertyReadError`. Set accepts only these three strings, not integers or null.
Selection is independent of rating and is never converted to XMP rating -1.
Lightcraft 0.14 maps these literal strings to `lc:flag` using `selection-enum`.
Its private `lc:settings` JSON is preserved; BW/inversion recipes are not implemented.
Use `PropertyAccess(packet, get_profile('lightcraft-0.14'))` for the Python property
API. CLI get/set/transfer detect the profile from `lc:settings` before retained
Lightroom history; explicit profile overrides still take priority. Detection uses
the namespace URI, regardless of prefix spelling. The marker identifies the
application, not a release number; 0.14 is the profile tested with the supplied fixture.
Plain/new XMP without application evidence keeps the general Lightroom mapping.
A new XMP explicitly using the Lightcraft profile does not invent a settings JSON;
without a marker, continue to supply the explicit profile when reopening it.

Lightroom XMP get/set raises `UnsupportedPropertyError`; transfers involving Lightroom
skips the unmapped selection and preserves it in a destination DOP even with
`delete_missing`. DOP/Lightcraft transfers support all three states, deletion of
missing shared flags, field filters and profile path/access overrides.

```powershell
sidecar-tools get Horse.xmp photo.selection
sidecar-tools set Horse.xmp --set 'photo.selection="reject"'
sidecar-tools transfer xmp-to-dop Horse.xmp Horse.CR2.dop --include photo.selection
```

```python
from sidecar_tools.properties import ID_SELECTION

adapter.set_prop(ID_SELECTION, "pick")  # PhotoLab10
selection = adapter.get_prop(ID_SELECTION, default=None)
```

```powershell
sidecar-tools set "Horse.CR2.dop" --set 'photo.selection="reject"'
sidecar-tools get "Horse.CR2.dop" --field photo.selection --format json
sidecar-tools set "scans/*.dop" --set 'photo.selection="none"'
```

Selection also appears in the DOP all-fields `get` report; it is omitted from
XMP's supported-fields report. Explicit XMP requests return an error.

Existing IPTC IDs retain their names and codecs. All adapter operations accept
`item_index=0` (another virtual copy for DOP; only zero for XMP).

## Missing values and failures

`get_prop(id, default=None)` returns the default **only for an absent storage
value**. Empty text, zero and false are values, not missing data. An invalid or
undecodable value raises `PropertyReadError`. Write-only fields also raise
`PropertyReadError` when read. Unsupported/disabled fields raise
`UnsupportedPropertyError`; unknown catalog IDs raise `MappingProfileError`.
Writes report failures through `PropertyError`.

Inversion and BW have `access: ["read", "write"]`, with conservative decoders.
`False` explicitly represents a recognized positive/reset or disabled operation;
it is never used as a fallback for an unreadable source.

| Property | Recognized settings |
| --- | --- |
| XMP inversion | Process 6.7 and a two-point `ToneCurvePV2012` Seq: `(0,255),(255,0)` is true; `(0,0),(255,255)` is false. Present curve names must be `Custom`. |
| DOP inversion | Active master curve with gamma 1: `{0,1,1,0}` or the supplied clipped `{0.015,1,0.99,0}` is true; `{0,0,1,1}` is false. An explicitly disabled tone curve is false. |
| XMP BW | Explicit saturation -100 is true; 0 is false. If present, process version must be 6.7. |
| DOP BW | Active HSL and colour grading, master hue 0 and saturation -100/0 give true/false. An explicitly disabled HSL stage is false. Other/missing activation combinations are ambiguous. |

DOP readers require settings version 21.3 and resolve `Overrides` over `Base` at
the top-level setting key. An override structure replaces the base structure;
missing members of a partial HSL structure are not guessed. A disabled stage
does not require decoding its inactive parameters. Numeric equivalents such as
`-100.0` are accepted; non-finite numbers, invalid shapes, duplicate properties,
custom active curves, non-unit gamma and ambiguous active settings raise
`PropertyReadError`. Completely absent operation settings return the default.

These IDs describe master-curve inversion and desaturation, not the final rendered
image. Other RGB curves, toning, colour treatments and corrections are outside
their scope. Reading a clipped inversion as true and transferring it to a new
target writes the standard linear recipe; it does not transfer the clipping.

Profile `access` defaults to `["read", "write"]` for older definitions. Enabled,
implemented bindings and registered codecs determine actual capabilities;
claiming `read` in an override does not invent a missing decoder.

## Development recipe effects

For Lightroom XMP, inversion sets a custom `ToneCurvePV2012` master sequence to
`0,255` / `255,0`; resetting uses `0,0` / `255,255`. Missing RGB curves are
initialized to identity, existing RGB curves are preserved, and a missing process
version becomes `6.7`. Other explicit process versions are rejected. An existing
`ToneCurveName2012` is also set to `Custom`. This does not remove a colour-film mask.

XMP BW sets `crs:Saturation` to `-100`; false resets it to `0`, not a previous
custom value. It is desaturation, not Lightroom's Black & White treatment.
It is independent of inversion and preserves other development settings.

For DOP, inversion enables the master curve with gamma 1 and points
`{0,1,1,0}` (negative) or `{0,0,1,1}` (positive). BW enables `ColorGradingActive`
and `HSLActive`, setting `HSLMaster.Hue=0` and saturation to `-100` or `0`.
These are explicit replacements under `Settings.Overrides`.

CLI `--invert`/`--no-invert` and `--bw`/`--no-bw` set the destination after
transfer. Omitted switches add no explicit edit; any supported source recipes
are still eligible for normal transfer and property filtering. Lightcraft's
private JSON recipes are not implemented.

## Overrides and transactional writes

Pass the effective profile to an adapter to use overrides:

```python
adapter = Lightroom6(packet, profile=overridden_profile)
adapter.set_prop(ID_LABEL, "Custom label")
```

Scalar/metadata paths and constraints honor profile overrides. Compound
development recipes currently have fixed paths and types: they can be disabled
or made inaccessible, but redirecting their component paths raises an error.
Such a change needs a corresponding recipe implementation; overrides never load
executable code. Recipe effects are documented in
[development recipe effects](#development-recipe-effects). The older named methods remain
application-specific convenience primitives; use `get_prop` / `set_prop` for
profile-aware access.

An explicit recipe write may replace an undecodable existing curve or saturation.
Its change report sets `before_readable=false`; it does not invent a previous
boolean. `get_prop` still raises for that original value.

`set_prop` edits one value in place. To validate a group without partially
changing the original, use `set_properties`, which returns a new document:

```python
from sidecar_tools.properties import set_properties, set_file

result = set_properties(document, profile, {
    ID_ORIENTATION: 8,
    ID_INVERT: True,
    ID_BW: True,
    "iptc.description": "Scanned negative",
})
document = result.document

result = set_file("Scan.tif.dop", profile, {ID_BW: True}, create_missing=True)
```

`set_file` supports `dry_run`, `item_index`, `image_name`, and catalog selection. File writes are atomic and refuse concurrent target changes. Missing
files require `create_missing=True`; an existing empty file is an error.
`create_sidecar(profile, image_name=image_name, scanned_at=scanned_at, properties={...})` uses the same property API.

## Conversion and command line

Read a single value with `get`, supplying the ID positionally or via `--field`:

```console
sidecar-tools get Scan.tif.dop photo.orientation
sidecar-tools get Scan.xmp --field development.bw --format json
```

Omit the ID to list all enabled, implemented readable fields, including missing
ones. Unknown, disabled, preserve-only, unverified and write-only bindings are
excluded from this automatic selection. An explicit request for such a field
produces an error row instead of silently omitting it.

```console
sidecar-tools get Scan.tif.dop
sidecar-tools get Scan.xmp --format json
```

`get` accepts `--profile` as an explicit override, repeated `--override`,
`--item-index` and the global
catalog options. It never writes or creates files. JSON reports contain `path`,
`profile`, `profile_selection`, `item_index`, `overrides`, `fields`, `failed` and `warnings`.
Each field has a `field_id` and one of these states:

- `present`: `value` retains its JSON type, including false, zero or empty text.
- `missing`: `value` is null; this is not a decoding failure.
- `error`: `error` describes the failure; there is no misleading null/false value.

Exit code 0 means no field errors (missing is allowed). Exit code 1 means at least
one field failed; the complete report still appears, including other values.
Invalid arguments, profiles or unreadable/malformed files exit with code 2 and a
diagnostic on stderr. A single-field JSON report uses the same structure as an
all-fields report. The Python equivalent is `get_file(path, profile, field_id=None)`
from `sidecar_tools.properties`.

### Automatic profile selection

`get` and `set` no longer require `--profile`. For existing files, selection uses
content rather than the filename extension:

- DOP: exact `Sidecar.Software` application/version and `Sidecar.Version` schema.
- Lightcraft XMP: the `lc:settings` property selects `lightcraft-0.14` before
  historical software markers, using namespace identity rather than prefix spelling.
- XMP: `xmp:CreatorTool` and the last `xmpMM:History` event's
  `stEvt:softwareAgent`. Supported markers must identify the same profile;
  unsupported or conflicting markers require an explicit `--profile`.
- XMP without application markers: use the sole general XMP profile as a format
  default. This is a mapping policy, not proof that Lightroom produced the file.
  `x:xmptk` identifies the XML toolkit and is not an application-version marker.

An existing empty or malformed file never receives a fallback profile. Unknown
DOP versions are not mapped to the nearest supported version. For a new file
with `set --create-missing`, `.dop` or `.xmp` selects the sole general profile of
that format; a missing/unknown extension or multiple candidates requires
`--profile`. Explicit profile selection always takes priority but does not bypass
the format/version validation performed by the adapter or codec.

Tables show the selected profile and selection method. JSON `profile_selection`
contains `method` (`explicit`, `dop-software-version`, `xmp-lightcraft-settings`, `xmp-application-metadata`,
`xmp-format-default` or `new-file-format-default`) and the supporting `evidence`.
User overrides are applied after profile selection.

```console
sidecar-tools set Scan.tif.dop --create-missing --set photo.orientation=8
sidecar-tools get Scan.xmp --profile lightroom-6.14 --format json
```

The Python read API also accepts an omitted profile:

```python
from sidecar_tools.properties import get_file
from sidecar_tools.detection import detect_profile

report = get_file("Scan.xmp", field_id=ID_ORIENTATION)
profile = detect_profile("Scan.tif.dop")
```

### Globs and multiple files for get/set

Both commands accept multiple paths or quoted glob patterns, including recursive
`**`. Each file gets its own profile detection and mapping overrides; `--profile`
remains an explicit override for every selected file. Mixed DOP/XMP selections
are supported when the requested properties can be handled by both profiles.

```console
sidecar-tools get "scans/**/*.dop" "scans/**/*.xmp" --field photo.orientation --format json
sidecar-tools get "scans/*.xmp" --continue-on-error --format json
sidecar-tools set "scans/**/*.dop" "scans/**/*.xmp" --set development.bw=true --dry-run
sidecar-tools set "scans/**/*.dop" "scans/**/*.xmp" --set development.bw=true --continue-on-error
sidecar-tools set A.xmp B.xmp --set photo.orientation=8
```

Use `--field ID` with multiple inputs. The previous `get PATH ID` spelling still
works for one path or glob. With exactly two positional arguments, a trailing
nonexistent bare name without a `.dop`/`.xmp` extension is interpreted as the
legacy field ID. Existing filenames always take precedence; use explicit paths
such as `./name` to disambiguate unusual filenames.

Selections are sorted and overlapping paths are deduplicated. Existing literal
filenames containing glob characters (for example `[Scan].xmp`) are accepted
literally. All patterns are expanded before any write. Unmatched patterns fail
the command before changes, even with `--create-missing`; a wildcard is never
used as a new filename. `set --create-missing` can create explicitly named missing
paths. It does not create parent directories, and `--image-name` requires one
selected file. Symlink destinations and distinct hard-link aliases are rejected
before batch writes.

A single literal input retains the existing single-file JSON report. Multiple
inputs or a glob use a batch report even if only one file remains after expansion:
`operation`, `planned`, `files`, `failed`, `written`, `not_processed`, `dry_run`.
Every processed file has a `path`, `status`, and its individual
read/edit report; profile selection details appear when selection succeeded.
For `get`, top-level `failed` counts failed files, while a file's own `failed`
counts unreadable fields. Field-level errors remain structured within `fields`.

Processing stops on the first failed file unless `--continue-on-error` is used.
Writes are atomic per file; earlier successful writes are not rolled back.
`--dry-run` validates without writing. Exit codes are 0 for success, 1 for
per-file/field failures, and 2 for invalid arguments or failed input planning.
`get` never writes any file. The Python batch API is
`sidecar_tools.property_batch.properties_batch(patterns, operation="get" | "set", ...)`.

`transfer` applies these rules independently to its source and target; glob processing
does so separately for every pair. Explicit `--source-profile` and
`--target-profile` take precedence on their respective sides. A direction checks
the selected formats and controls batch filename pairing; it does not select an
application version. See [per-file batch reports](transfer-batch.md).

`transfer_files(source, target, create_missing=True)` also detects omitted
profiles. It accepts explicit profile objects or IDs, `source_overrides`,
`target_overrides`, and an optional `direction` format check.

Conversion matches canonical IDs, reads the source codec and writes the target
codec. `transfer_documents` and `transfer_files` support DOP→XMP, XMP→DOP and
same-format profile transfers. Only fields readable in the source and writable
in the target qualify. Known BW and inversion values transfer in both directions.
An unreadable source development recipe is skipped with a warning and reason
`unreadable-source-recipe`; its target is preserved. Ordinary undecodable metadata
still aborts conversion. Missing development recipes are also preserved even
with `delete_missing=True`: deleting their components could expose inherited
settings or affect other corrections, and absence is not a request to reset them.
Use an explicit false value for a reset. Same-format transfer copies supported fields, not
all opaque XML/development subtrees; existing unsupported target content stays.

Explicit destination values can be applied after conversion with
`transfer_files(..., properties={ID_BW: True})`. Existing `invert` and `bw`
arguments are aliases for those canonical IDs and honor target overrides.
Explicit values take precedence, excluding those fields from source conversion.

```console
sidecar-tools fields --field development.bw --format json
sidecar-tools mappings show photolab-10.4 --field development.bw --format json
sidecar-tools set Scan.tif.dop --profile photolab-10.4 --create-missing --set photo.orientation=8 --set development.invert=true --set development.bw=true
sidecar-tools transfer dop-to-xmp Scan.tif.dop Scan.xmp --create-missing --set development.bw=true
sidecar-tools transfer xmp-to-xmp Source.xmp Target.xmp --create-missing
```

`--set ID=JSON` is repeatable and accepts JSON strings, numbers or booleans as
appropriate. Quote text values as JSON and escape shell quotes as required by
your shell. Duplicate IDs and conflicting convenience flags are errors. The
`set` command accepts repeated `--override` files and `--dry-run`. The unified
`transfer` command supports `--set` with single files or globs in all four
directions. Same-format automatic pairing requires `--target-dir`.

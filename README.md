# sidecar-tools

A Python library and command-line utility for DOP and XMP sidecars. Independent
document APIs are combined with versioned metadata mappings, user overrides and
batch transfers. The DOP adapter is based on PhotoLab 10.4 fixtures.
XMP mappings cover Lightroom 6.14 and Lightcraft 0.14. Lightcraft's `lc:settings`
marker takes precedence over retained Lightroom history; its `lc:flag` maps to
`photo.selection` (`pick`, `reject`, `none`). Private development settings are preserved.

The original code is licensed under [Apache 2.0](LICENSE). Bundled IPTC
TechReference data remains under CC BY 4.0; see [NOTICE](NOTICE) and
[licensing details](docs/licensing.md). Both licenses and attribution notices
are included in wheels and source distributions.

## Architecture

- `sidecar_tools.dop`: general syntax parsing, independent of PhotoLab versions and XMP.
- `sidecar_tools.adapters.photolab10`: metadata semantics and paths for a specific version.
- `sidecar_tools.metadata`: a shared model for transferring metadata.
- `sidecar_tools.xmp`: standard-library XML sidecars with no runtime dependencies.
- `sidecar_tools.properties`: common get/set API using canonical property IDs.
- `sidecar_tools.mappings`: field catalog, versioned storage profiles and user overrides.
- `sidecar_tools.transfer_batch`: glob expansion, sidecar pairing and batch reports.

The document libraries are independently usable:

```python
from sidecar_tools import dop, xmp

document = dop.load("Photo.CR2.dop")
packet = xmp.load("Photo.xmp")
```

See the [standalone XMP API](docs/xmp.md). The distribution and CLI are named
`sidecar-tools`; Python imports use `sidecar_tools`. The checkout directory name
does not affect either name.

The parser may be able to read an unknown DOP version even when no adapter
supports its metadata schema. The current adapter accepts
`Sidecar.Version = "21.0"` and `DxO PhotoLab 10.x`; only the 10.4 sample has
been tested. `Settings.Version = "21.3"` identifies the development settings
schema separately from the sidecar version. Automatic DOP profile detection
currently requires the bundled PhotoLab 10.4 software/schema match; the parser's
ability to read a file does not establish application compatibility.

## Supported applications and properties

| Application/profile | Supported reads, writes and transfers | Preserved or unsupported |
| --- | --- | --- |
| PhotoLab 10.4 (`photolab-10.4`) | 30 IPTC bindings, rating, literal color label, TIFF orientation, GPS latitude/longitude/altitude, pick/reject/none, known inversion and desaturation recipes | Unmapped DOP fields and unrelated settings are preserved. Custom/ambiguous curves are not interpreted as a known inversion. |
| Lightroom 6.14 (`lightroom-6.14`) | Corresponding IPTC fields, rating, literal label, TIFF orientation, GPS, known Camera Raw inversion and desaturation recipes | Catalog pick/reject flags are not mapped. Unmapped XMP extensions and unrelated development settings are preserved. |
| Lightcraft 0.14 (`lightcraft-0.14`) | Standard XMP IPTC fields, rating, literal label, TIFF orientation, GPS, and `lc:flag` as `photo.selection` (`pick`, `reject`, `none`) | `lc:settings` JSON and other private fields are preserved. Lightcraft BW, inversion, crop and other development-setting conversion are not implemented. |

Lightcraft uses its own profile even when old Lightroom history remains in the
packet: detection checks the `lc:settings` namespace URI first. This marker
identifies Lightcraft, not its release; 0.14 is the version of the supplied fixture.
Flag spellings come from user-supplied XML. Automated tests cover metadata/flag
transfer and preservation of the JSON; they do not establish that every edit has
been reopened successfully in Lightcraft. TIFF orientation mapping does not
rewrite Lightcraft's separate JSON orientation/crop settings.

GPS values use signed decimal degrees and metres in the common API. Flat and
hierarchical keywords, multivalue IPTC reductions, and structured IPTC Extension/
PLUS fields are not generally converted; unmapped destination data is retained.
The catalog lists more fields than a given profile implements. Use `mappings show`
for storage bindings and `get` for the supported readable properties of a file.

## Installation

Requires Python 3.10+. DOP parsing and the XMP sidecar implementation have no
third-party runtime dependencies. They work with regular Python on Windows.

Install from a local checkout:

```shell
python -m pip install -e .
```

On Windows, a virtual environment can be used without activation:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\sidecar-tools.exe --help
```

The installed `.exe` is the CLI launcher. An editable installation runs the current
checkout code; the launcher's modification date does not indicate the code version.
`python -m sidecar_tools` is equivalent when run with the same Python environment.

## Command-line quick start

The commands are `fields`, `mappings`, `get`, `set` and `transfer`. `transfer`
handles both individual files and quoted globs; there is no separate `batch` command.

```shell
sidecar-tools --version
sidecar-tools get Photo.CR2.dop --format json
sidecar-tools get "photos/**/*.xmp" --field iptc.imageRating --format json
sidecar-tools set "scans/*.dop" --set photo.orientation=8 --set development.bw=true --dry-run
sidecar-tools set Photo.xmp --set 'photo.selection="pick"'
```

The last command requires a Lightcraft profile/marker; Lightroom selection is
unsupported. Omit `--dry-run` to apply a previewed edit. `--set` values are JSON
(strings need double quotes, booleans use `true`/`false`). Profiles are detected
independently for each file; `--profile` overrides detection for `get/set`, while
`--source-profile` and `--target-profile` do so for `transfer`. Explicit overrides
have priority. See [the common property API and CLI](docs/properties.md).

## Reading and editing DOP files

For **new** sidecars, use the common creation API (since 0.1.1), without branching
on DOP/XMP. `scanned_at` must be a timezone-aware `datetime`; it is kept separate
from metadata construction time and historical IPTC dates.

```python
from datetime import datetime, timezone
from pathlib import Path
from sidecar_tools import create_sidecar, serialize_sidecar, sidecar_path

raw_path = Path('Photo.CR3')
profile = 'photolab-10.4'  # or lightroom-6.14 / lightcraft-0.14
sidecar = create_sidecar(profile, image_name=raw_path.name,
                         scanned_at=datetime.now(timezone.utc),
                         properties={'photo.orientation': 8, 'iptc.title': 'Film scan'})
destination = sidecar_path(raw_path, profile)
content = serialize_sidecar(sidecar).encode('utf-8')
# Validate every destination, then use your own safe output writer.
```

No files are written. Two XMP profiles produce the same destination; callers
must reject collisions. Existing documents must be loaded and updated separately,
not replaced with newly created packets. See [creation API and time semantics](docs/sidecar-creation.md)
for the return type, validation, multi-output planning and RPi installation.

### Low-level DOP editing

```python
from decimal import Decimal
from sidecar_tools import dop

document = dop.load("tests/fixtures/photolab/10.4/Test01.jpg.dop")
sidecar = document["Sidecar"]
items = sidecar["Source"]["Items"].sequence()
item = items[0]

print(sidecar["Software"], sidecar["Version"])
print(item["Rating"], item["Settings"]["Version"])
assert item["GPSLongitude"] == Decimal("14.003333333333334")

item["Rating"] = 5
dop.dump(document, "Test01.edited.jpg.dop")
```

`load`/`dump` work with UTF-8 files; `loads`/`dumps` work with strings.
An unchanged document is written back exactly, including its BOM, line endings,
and comments. Changing an existing value replaces only that value's source span.
Adding, removing, or renaming an entry reformats the containing table and discards
comments within that table. Use `dumps(document, preserve_format=False)` to
reformat the entire document.

`dump` overwrites an existing file at the specified path. It does not create a
backup, and writes are not transactional. The examples use separate output files.
These low-level document edits do not automatically refresh metadata timestamps;
use the property API, adapters or CLI for semantic edits with timestamp bookkeeping.

Tables are represented as `Table(entries=[Entry(key, value), ...])`. This preserves
entry order, mixed named and anonymous entries, duplicate keys, and ambiguous
empty `{}` tables without forcing them into dictionaries or lists. `key=None`
denotes an anonymous entry.

`table["Name"]` reads a named entry and raises an error if the key is duplicated.
`table[4]` refers to an explicit `[4]` key, while `table.sequence()[0]` accesses
the first anonymous entry. `sequence()` rejects tables containing named entries
and returns a new list of references to the values. To add or remove entries,
modify `table.entries` directly.

Supported syntax:

- One or more top-level assignments: `Name = value`.
- Nested tables, anonymous entries, and keys such as `Name`, `["name"]`, and `[42]`.
- Single- or double-quoted strings, Unicode, and escape sequences
  `\\`, `\"`, `\'`, `\/`, `\n`, `\r`, `\t`, `\b`, `\f`, `\a`, `\v`.
- Integers (`int`), decimal and scientific notation (`Decimal`), `true`, `false`, and `nil`.
- Comma or semicolon table separators, trailing separators, and `--` / `--[[...]]` comments.

This implements a subset of Lua-like syntax observed in DOP files, not a complete
Lua grammar or an official DOP specification. Expressions, function calls, long
strings, hexadecimal numbers, and other escape sequences are not implemented.
Unsupported syntax raises `DopSyntaxError` with a line and column number.
The parser never executes input. Table nesting is limited to 128 levels; use
`max_depth` to set a lower limit. Use `Decimal` for fractional values when editing
documents programmatically.

## Metadata transfer

The profile-driven engine supports DOP→XMP, XMP→DOP, DOP→DOP and XMP→XMP,
including transfers between different XMP application profiles. It matches canonical
IDs and applies source/target codecs and user overrides. Only supported shared
fields are transferred; unmapped destination fields remain untouched. See
[transfer options and API](docs/transfer.md).

For multiple sidecars, use quoted globs:

```shell
sidecar-tools transfer dop-to-xmp "photos/**/*.dop" --target-dir exported --source-root photos --create-missing --dry-run
sidecar-tools transfer xmp-to-dop "photos/*.xmp" --image-extension .CR2 --create-missing
sidecar-tools transfer xmp-to-xmp "photos/*.xmp" --target-dir exported --create-missing
```

See [batch naming, options and reports](docs/transfer-batch.md) and
[development recipe effects](docs/properties.md#development-recipe-effects).

```shell
sidecar-tools transfer dop-to-xmp Photo.CR2.dop Photo.xmp --create-missing --dry-run
sidecar-tools transfer dop-to-xmp Photo.CR2.dop Photo.xmp --create-missing
sidecar-tools transfer xmp-to-dop Photo.xmp Photo.CR2.dop --delete-missing
sidecar-tools transfer dop-to-xmp Photo.CR2.dop --target Photo.xmp --include 'iptc.*' --exclude iptc.imageRating
```

Missing source fields preserve destination values unless `--delete-missing` is
set. Missing destination files require `--create-missing`. The source must exist.
`--include` and `--exclude` are repeatable, case-sensitive globs on canonical IDs;
exclusions win and protect fields even with `--delete-missing`. Same-format glob
transfers require `--target-dir`. They copy mapped properties, not entire packets
or unknown source settings. Destination-only data is preserved, not recovered
from an intermediate DOP.

New DOP image names are inferred from sidecar filenames, XMP filename properties,
or a unique adjacent image; `--image-name` is an explicit override. Minimal DOPs
include `Settings.Version = "21.3"`, required by the tested PhotoLab workflow.
New XMP packets are generated with RDF wrappers and namespace declarations, without
copying a fixture template. New/unmarked XMP uses the general Lightroom profile
unless overridden; creating a Lightcraft-targeted packet does not invent its private
settings JSON, so it may still need an explicit profile on later reads.

### Simple rating/label API

The convenience API supports `Rating ↔ xmp:Rating` (0–5) and
`ColorLabel ↔ xmp:Label` (literal text). `None` means the value is absent and
should not be transferred. Zero and an empty label are explicit updates.
XMP rating `-1` is refused: selection is handled separately through
`photo.selection`, not through negative star ratings.

Lightroom's displayed label color depends on its configured label names.
For example, `Yellow` and the Czech label `Žlutá` are not translated automatically.
DxO's handling of custom label names has not been verified.

```python
from pathlib import Path
from sidecar_tools import dop
from sidecar_tools.adapters import PhotoLab10
from sidecar_tools import xmp

document = dop.load("tests/fixtures/photolab/10.4/Test01.jpg.dop")
adapter = PhotoLab10(document)

# DOP -> XMP: load the existing packet to preserve unrelated properties.
source_xmp = Path("Test01.xmp")
packet = xmp.loads(source_xmp.read_text(encoding="utf-8") if source_xmp.exists() else "")
xmp.write_metadata(packet, adapter.read_metadata(item_index=0))
Path("Test01.export.xmp").write_text(xmp.dumps(packet), encoding="utf-8")

# XMP -> DOP: select the target item explicitly, including virtual copies.
adapter.write_metadata(xmp.read_metadata(packet), item_index=0)
dop.dump(document, "Test01.import.jpg.dop")
```

The common property API, adapters and transfers preserve unrelated DOP values and XMP properties. Actual DOP edits
refresh the selected item's `ModificationDate` and `Sidecar.Date` in UTC, while
preserving `CreationDate` and UUIDs. No-op edits leave timestamps unchanged.
XMP edits refresh `xmp:MetadataDate` while retaining `xmp:CreateDate`,
`xmp:ModifyDate` and capture dates; the image file itself is not modified.
Transfers explicitly choose source values over destination values; they do not
perform timestamp-based conflict resolution or automatic synchronization.
## Tests and packaging

GitHub Actions runs on pushes, pull requests and manual dispatch. The
[Tests and distributions workflow](.github/workflows/ci.yml) tests the installed
package on Linux and Windows with Python 3.10, 3.11, 3.13 and 3.14. After all tests
pass, it builds an sdist and a universal wheel from that sdist, validates package
metadata and tests the installed wheel again.

Download both files from **Actions → Tests and distributions → the successful
run → Artifacts → sidecar-tools-distributions**. Artifacts are retained for 30
days. This workflow does not publish to PyPI or create GitHub releases and needs
no publishing credentials.

```shell
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

Build wheel and source distribution into `dist/` with `build.bat` on Windows
or `sh build.sh` on Linux/macOS. The scripts work from any current directory and
prefer an active virtual environment, then the checkout's `.venv`, then Python
on PATH. Set `PYTHON` to an interpreter path to override this selection.
They require the `build` package (included in the `dev` extra above).

```powershell
.\build.bat
.\build.bat --wheel
```

```sh
sh build.sh
sh build.sh --wheel
```

Extra arguments are passed to `python -m build`. By default, build dependencies
are installed in an isolated environment, which may require network access.
For offline builds with `build` and setuptools 77+ already installed, pass
`--no-isolation`. The default builds the wheel from the newly generated sdist.

Tests cover DOP parsing, localized edits, decimal/GPS precision, version checks,
metadata transfer, property get/set, glob processing, filters, overrides and timestamps.
Legacy Camera Raw and Lightcraft fixtures cover preservation of unrelated settings.
All tests run against the standard-library implementation; no optional runtime is required.

The package includes the parser, standard-library XMP backend and separate adapters;
the source distribution includes tests,
DOP/XMP fixtures and documentation, but excludes image binaries. Wheel and sdist
include the bundled IPTC reference, attribution notices and license texts. Building
requires setuptools 77+ for SPDX license metadata; `python -m build` handles the
build requirements in isolation.

## Metadata catalog and mapping profiles

The official IPTC TechReference JSON is imported at runtime. Canonical field IDs,
descriptions and standard metadata are separate from versioned PhotoLab/Lightroom/Lightcraft
storage profiles. User overrides can change bindings and constraints without
editing the bundled profiles.

```shell
sidecar-tools fields --field iptc.countryCode --format json
sidecar-tools mappings list
sidecar-tools mappings show photolab-10.4
sidecar-tools mappings show lightcraft-0.14 --field photo.selection
sidecar-tools mappings compare photolab-10.4 lightroom-6.14 --format json
```

These commands inspect definitions; they do not modify files. Transfer support
depends on the effective profiles, codecs and access settings, not merely on an
ID appearing in the catalog. Application compatibility is bounded by the supplied
fixtures and manual tests. The bundled reference is
used offline; another downloaded reference can be supplied explicitly.

See [metadata mapping](docs/metadata-mapping.md) for runtime import, the complete
IPTC mapping table, constraints, user overrides, and fixture limitations.
See the [IPTC attribution notice](src/sidecar_tools/mappings/data/NOTICE.md) for the
reference data's CC BY 4.0 license and source.

## Roadmap

1. Extend application round-trip coverage, particularly for multiple creators,
   hierarchical keywords, GPS boundaries and virtual copies.
2. Verify multi-value DxO encodings and add corresponding codecs.
3. Add three-way synchronization and optional backups to the explicit directional
   transfers, change previews, and atomic writes.
4. Support additional application versions and development operations through
   fixture-validated profiles/adapters, including Lightcraft's JSON settings.

Manual tests have confirmed minimal DOP loading in PhotoLab 10.4, TIFF orientation
codes, DOP selection states and IPTC display in the 25–28 controls. XMP development
variants were also reported working in Lightroom. These checks are not a complete
cross-application certification: catalog/cache state can affect loading. See the
[manual test records](manual-tests/minimal-sidecars/README.md) for individual probes.

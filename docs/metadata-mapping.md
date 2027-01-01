# Metadata catalog and application profiles

The catalog describes meaning. Application profiles describe storage. A mapping
between applications is the join of their enabled bindings on a stable field ID.
This avoids a separate hard-coded table for every application pair.

The registry APIs inspect and manipulate definitions. The separate
[transfer engine](transfer.md) executes supported codecs using these profiles and
user overrides. Profiles cannot load arbitrary conversion code.

## Runtime import of the official IPTC reference

The default catalog is built at runtime from the bundled, unmodified
[IPTC TechReference 2025.1 JSON](https://iptc.org/std/photometadata/specification/iptc-pmd-techreference_2025.1.json).
IPTC also publishes [YAML](https://iptc.org/std/photometadata/specification/iptc-pmd-techreference_2025.1.yml).
This library imports JSON with the Python standard library and needs no YAML parser.

The reference supplies 66 top-level fields and 99 concrete structure-member
definitions. AltLang's language placeholders are represented by the logical
`lang-alt` type instead of being assigned artificial field IDs. Supplemental
project definitions cover legacy categories, GPS, orientation, labels, hierarchy,
and other XMP properties observed in Horse. This is not a catalog of every DxO
development parameter or every possible EXIF tag.

No network request is made at import time. A pinned reference makes operation
offline and reproducible. To use a downloaded version, provide it explicitly:

```python
from sidecar_tools.mappings import load_iptc_reference, get_profile, compare_profiles

catalog = load_iptc_reference("iptc-pmd-techreference_2025.1.json", version="2025.1")
dxo = get_profile("photolab-10.4", catalog=catalog)
lr = get_profile("lightroom-6.14", catalog=catalog)
comparison = compare_profiles(dxo, lr, catalog=catalog)
```

```shell
sidecar-tools --iptc-reference iptc-pmd-techreference_2025.1.json --iptc-version 2025.1 fields --format json
```

`version` identifies the supplied reference; it is not guessed from a file name.
Loading another standard version does not assert that PhotoLab or LR supports
new fields. Their profiles remain separately versioned and validated against
the selected catalog. A complete custom catalog can be loaded with
`load_catalog()` or `--catalog`.

The reference is CC BY 4.0. Original attribution, links and transformation notes
are included in the [packaged notice](../src/sidecar_tools/mappings/data/NOTICE.md).

## Canonical definitions

Each field contains:

- `id`: stable, readable ID, independent of applications and array positions.
- `label`, `logical_type`: name and logical value shape.
- `description`: upstream help text when available, otherwise null for standard
  fields without help text. Project fields may have an authored description.
- `description_source`: source URL, or null for project-authored descriptions.
- `standard`: original IPTC reference path, version, XMP identifier, occurrence,
  data format, IIM identifier/byte limit, and attribution.
- `constraints`: semantic requirements, with an evidence classification.

Examples of IDs are `iptc.title`, `iptc.countryCode`, `iptc.creatorNames`, and
`iptc.struct.CreatorContactInfo.city`. The underlying IPTC identifiers remain
unchanged. Project-only names use `photo.*`, `legacy.*`, or `xmp.*` namespaces.
Standard spelling is retained even where an upstream identifier looks unusual.

Descriptions currently come from TechReference `helptext`, not the formal
Definition row of the prose specification. The source and description kind are
retained so a richer description can be added later without losing attribution.

## Versioned storage profiles

Bundled profiles are `photolab-10.4` and `lightroom-6.14`. Selection is explicit:
there is no nearest-version fallback. The DxO profile records sidecar version
21.0. Settings version 21.3 is a different schema and is not an IPTC profile ID.

Each binding contains a `field_id`, one or more `properties`, a named `codec`,
`status`, `enabled`, and `notes`. Property definitions contain:

| Property | Meaning |
| --- | --- |
| `path` | DOP table path, with `*` denoting explicit item selection; or namespace-qualified XMP property/struct-member path. |
| `value_type` | Storage shape, such as text, integer, lang-alt, seq-text, bag-text or struct. |
| `constraints` | Length/cardinality requirements and their evidence. |
| `observed_lengths` | Lengths seen in the fixture, never automatically promoted to constraints. |

Namespace prefixes resolve to URIs in the profile. The same canonical field can
have several storage properties, e.g. GPS altitude and its reference flag.
Nested IPTC Extension/PLUS groups with no established DxO counterpart are
preserved as structures. They are not flattened into superficially similar fields.

The status values are `implemented` (30 IPTC bindings plus rating/label/orientation), `proposed`
(candidate bindings), `unverified` (additional behavior needs fixtures), and
`preserve-only` (known data without an established transfer).
`mapped` in a comparison means matching IDs, not proven lossless conversion.
Similarly, `codec` is a declarative identifier; profiles cannot load executable
Python conversion code.

### Length and cardinality

Use explicit length units: `characters` or `utf8-bytes`. `min_length`,
`max_length`, and `allowed_lengths` describe string values; `min_items` and
`max_items` describe containers. A null limit means unknown, not unlimited.
Evidence is `unknown`, `standard`, `verified`, or `user`.

For `iptc.countryCode`, the DOP marker `_IS` has length 3 and the XMP marker `LR`
has length 2. Neither observation establishes an application limit.
IPTC permits ISO 3166 alpha-2 or alpha-3 codes; its legacy IIM limit of three
bytes must not be copied to an XMP application constraint. See the
[IPTC Country Code specification](https://www.iptc.org/std/photometadata/specification/IPTC-PhotoMetadata-2023.1.html#_country_code_legacy).

If an application really requires alpha-2, conversion from `CZE` to `CZ` needs
a country-code lookup. Truncating to `CZ` happens to work for that example but
is not a general conversion rule. This release does not implement that lookup
but does enforce explicit storage length/cardinality constraints during transfer.
It does not validate all semantic rules from the canonical IPTC standard.

## User overrides

Bundled profiles remain unchanged. Apply explicit overrides in order; the last
override wins for the keys it supplies. Objects merge recursively, arrays replace
in full, and null is a value rather than a deletion operator. Fields are keyed
by canonical ID, never by list position. Use `enabled: false` to disable a binding.

A minimal override is:

```json
{
  "schema_version": 1,
  "profile": "lightroom-6.14",
  "fields": {
    "iptc.title": {"enabled": false}
  }
}
```

The [country-code example](../examples/overrides/lightroom-country-code.json)
sets an explicit user requirement of exactly two characters. It is not evidence
of a Lightroom restriction. Because `properties` is an array, that example
supplies the complete replacement property definition.

```shell
sidecar-tools mappings show lightroom-6.14 --override examples/overrides/lightroom-country-code.json --field iptc.countryCode --format json
sidecar-tools mappings compare photolab-10.4 lightroom-6.14 --target-override examples/overrides/lightroom-country-code.json --format json
```

The effective profile records `applied_overrides`. Unknown field IDs, undeclared
namespaces, duplicate enabled paths, invalid limits and a mismatched target
profile are rejected. Adding a binding for another existing catalog field is
allowed when its complete definition is supplied. New semantic fields require
a custom catalog, rather than silently accepting a likely typo in an override.

## Inspection commands

All commands also work as `python -m sidecar_tools ...` after installation:

```shell
sidecar-tools fields
sidecar-tools fields --field iptc.countryCode --format json
sidecar-tools mappings list
sidecar-tools mappings show photolab-10.4
sidecar-tools mappings show lightroom-6.14 --format json
sidecar-tools mappings compare photolab-10.4 lightroom-6.14
```

## Evidence and transfer policy

The 30 IPTC bindings compare
[`Test01.jpg.dop`](../tests/fixtures/photolab/10.4/Test01.jpg.dop) with
[`Horse.xmp`](../tests/fixtures/lightroom/6/Horse.xmp).
The fixtures establish field paths and RDF shapes, not a successful cross-app
round trip. Lightroom 6.14 is recorded in the XMP history.

The transfer engine applies the following policy:

- Patch existing destination documents and preserve unmapped fields. A new XMP
  created solely from DOP cannot restore metadata that DOP never contained.
- Missing values mean no update. Deletion requires `--delete-missing` and applies only to shared, enabled,
  supported bindings. Empty text is a present literal value.
- Text fields transfer literally; struct members update without replacing siblings.
- Language alternatives use `x-default`; retain other languages in the existing
  XMP and report them as not representable in DOP. A present source language array without `x-default` is rejected. An updated default can leave translations stale.
  Distinct `x-default` and translated values are preserved, including two-entry arrays.
- Creator sequences and category/code bags are only mapped for one value until
  DxO's multi-value encoding is verified. Reject ambiguous reductions; do not
  split on guessed delimiters or silently take the first value.
- The explicit transfer direction chooses source values over destination values.
  There is no automatic conflict resolution or timestamp comparison.

Do not confuse contact city with image city; caption with EXIF UserComment;
copyright notice with rights status or a rights URL; or legacy image location
with IPTC Extension LocationCreated/LocationShown. The placeholder
`_LR_HEADLINE_` is actually stored in `CiUrlWork`, while `_LR_COMPANY_` is in
`photoshop:Category`: mapping follows the property, not the marker's spelling.

The current Horse sample has orientation 8 in both formats, flat XMP keywords,
GPS coordinates in degrees/decimal minutes, and altitude 499 without an explicit
altitude reference. User checks additionally confirmed PhotoLab normal=1,
left rotation=8 and left rotation followed by horizontal flip=7. Orientation is
now implemented as direct TIFF values 1–8; the remaining states follow that
convention. GPS latitude, longitude and altitude are now implemented using decimal
arithmetic. Read/write round trips, S/W hemispheres, negative altitude and boundary
values have automated tests; application verification of negative/boundary cases
remains pending. XMP GPSAltitudeRef defaults to 0 when absent, as specified by
[Exif 2.2](https://exiv2.org/Exif2-2.PDF); the codec reports use of that default.
The [Adobe EXIF namespace reference](https://developer.adobe.com/xmp/docs/xmp-namespaces/exif/)
defines XMP coordinate and altitude storage. Hierarchy encoding remains unverified.

## Existing components

- [IPTC TechReference](https://iptc.org/std/photometadata/documentation/techreference/)
  supplies the standard catalog. This project imports it instead of maintaining
  another copy of its definitions.
- [IPTC Photo Metadata Engine](https://github.com/nitmws/iptc-photometadata-engine)
  processes standard metadata and ExifTool objects, but targets Node.js.
- [PyExifTool](https://pypi.org/project/PyExifTool/) provides a Python interface
  to the external ExifTool application for file metadata I/O.
None of these components replaces the DxO DOP grammar and application-specific
adapter. XMP sidecars are handled directly using the Python standard library.

## IPTC mapping table

The table below is a readable view of the profile bindings; the JSON profiles
are the authoritative definitions. These codecs are implemented and fixture-tested;
application round-trip verification remains outstanding.

| Canonical ID | DxO IPTC key | XMP property | XMP shape |
| --- | --- | --- | --- |
| `iptc.struct.CreatorContactInfo.address` | `contactAddress` | `Iptc4xmpCore:CreatorContactInfo/Iptc4xmpCore:CiAdrExtadr` | `text` |
| `iptc.struct.CreatorContactInfo.city` | `contactCity` | `Iptc4xmpCore:CreatorContactInfo/Iptc4xmpCore:CiAdrCity` | `text` |
| `iptc.struct.CreatorContactInfo.country` | `contactCountry` | `Iptc4xmpCore:CreatorContactInfo/Iptc4xmpCore:CiAdrCtry` | `text` |
| `iptc.creatorNames` | `contactCreator` | `dc:creator` | `seq-text` |
| `iptc.jobtitle` | `contactCreatorsJobTitle` | `photoshop:AuthorsPosition` | `text` |
| `iptc.struct.CreatorContactInfo.emailwork` | `contactEmail` | `Iptc4xmpCore:CreatorContactInfo/Iptc4xmpCore:CiEmailWork` | `text` |
| `iptc.struct.CreatorContactInfo.phonework` | `contactPhone` | `Iptc4xmpCore:CreatorContactInfo/Iptc4xmpCore:CiTelWork` | `text` |
| `iptc.struct.CreatorContactInfo.postalCode` | `contactPostalCode` | `Iptc4xmpCore:CreatorContactInfo/Iptc4xmpCore:CiAdrPcode` | `text` |
| `iptc.struct.CreatorContactInfo.region` | `contactState` | `Iptc4xmpCore:CreatorContactInfo/Iptc4xmpCore:CiAdrRegion` | `text` |
| `iptc.struct.CreatorContactInfo.weburlwork` | `contactWebsite` | `Iptc4xmpCore:CreatorContactInfo/Iptc4xmpCore:CiUrlWork` | `text` |
| `legacy.category` | `contentCategory` | `photoshop:Category` | `text` |
| `iptc.description` | `contentDescription` | `dc:description` | `lang-alt` |
| `iptc.captionWriter` | `contentDescriptionWriter` | `photoshop:CaptionWriter` | `text` |
| `iptc.headline` | `contentHeadline` | `photoshop:Headline` | `text` |
| `legacy.supplementalCategories` | `contentOtherCategories` | `photoshop:SupplementalCategories` | `bag-text` |
| `iptc.subjectCodes` | `contentSubjectCode` | `Iptc4xmpCore:SubjectCode` | `bag-text` |
| `iptc.cityName` | `imageCity` | `photoshop:City` | `text` |
| `iptc.countryName` | `imageCountry` | `photoshop:Country` | `text` |
| `iptc.countryCode` | `imageCountryCode` | `Iptc4xmpCore:CountryCode` | `text` |
| `iptc.intellectualGenre` | `imageIntellectualGenre` | `Iptc4xmpCore:IntellectualGenre` | `text` |
| `iptc.sublocationName` | `imageLocation` | `Iptc4xmpCore:Location` | `text` |
| `iptc.sceneCodes` | `imageSceneCode` | `Iptc4xmpCore:Scene` | `bag-text` |
| `iptc.provinceState` | `imageState` | `photoshop:State` | `text` |
| `iptc.usageTerms` | `rightsUsageTerms` | `xmpRights:UsageTerms` | `lang-alt` |
| `iptc.copyrightNotice` | `statusCopyrightNotice` | `dc:rights` | `lang-alt` |
| `iptc.creditLine` | `statusCreditLine` | `photoshop:Credit` | `text` |
| `iptc.instructions` | `statusInstructions` | `photoshop:Instructions` | `text` |
| `iptc.jobid` | `statusJobIdentifier` | `photoshop:TransmissionReference` | `text` |
| `iptc.source` | `statusSource` | `photoshop:Source` | `text` |
| `iptc.title` | `statusTitle` | `dc:title` | `lang-alt` |

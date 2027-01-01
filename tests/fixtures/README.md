# Metadata fixtures

The fixtures include application-produced samples and explicitly synthetic recipe
samples used to investigate file syntax and metadata representation. Placeholder values are probes, not examples of
valid controlled-vocabulary codes or production metadata.

| File | Role |
| --- | --- |
| `photolab/10.4/Test01.jpg.dop` | PhotoLab 10.4, sidecar 21.0, settings 21.3; 30 populated IPTC fields, rating 0, Yellow label, empty keywords. |
| `lightroom/6/Horse.xmp` | Lightroom 6.14, as recorded in `xmpMM:History`; populated IPTC Core, Extension, PLUS and technical metadata. |
| `camera-raw/3.1/Img_9152.xmp` | Complete user-supplied legacy XML: `crs:Version=3.1`, XMP toolkit `3.0-28`, framework `1.6`. Contains crop settings, EXIF, an `xap` prefix and multiple RDF descriptions, but no MetadataDate. The host application/version is unknown; the directory records the embedded Camera Raw version, not an inferred Lightroom release. |
| `lightcraft/0.14/Horse.xmp` | User-identified Lightcraft 0.14 sample. Standard metadata plus JSON `lc:settings` (schema version 1, process 28), `lc:flag` and `lc:location`. The application release is not recorded in these fields. `lc:settings` selects the Lightcraft profile before retained Lightroom 6.14 history. Tests cover metadata and pick/reject/none transfer plus preservation of development settings. The fixture contains none; pick/reject spellings were supplied separately by the user. |
| `xmp-recipes/` | Synthetic process 6.7 negative and negative-plus-desaturation packets, independent of external project presets. |
| `photolab/10.4/TestBW_*.jpg.dop` | Additional syntax/development fixtures. Their names alone do not establish EXIF orientation semantics. |
| `images/Horse.CR2` | Source image for manual application tests; not included in the source distribution. |

Test01/TestBW samples live in their versioned directory. Local sidecars or backups
outside the listed fixtures are not required by the automated tests.

The mapping compares DxO field names from Test01 with XMP paths and RDF types
from Horse. All 30 DxO IPTC fields have candidate counterparts, but the samples
contain different values and are not an application round-trip test.

Further fixtures should cover multiple creators/categories/codes, language
alternatives, empty versus deleted values, keyword hierarchies, all orientation
states, color-label sets, and negative/boundary GPS values. Save before/after
files and record the exact UI action and application version.

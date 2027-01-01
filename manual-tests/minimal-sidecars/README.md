# Minimal sidecar application tests

Generated from scratch through sidecar-tools using photolab-10.4 and lightroom-6.14 profiles.
The TestBW_pos.jpg.dop / TestBW_inverted.jpg.dop fixtures informed the recipes; their full presets are not copied.
No image files are included or renamed. Every DOP names Horse.CR2 internally.

## Manual procedure

1. Use a disposable copy of a real Horse.CR2 image for each variant, preferably in a fresh directory.
2. Test PhotoLab with Horse.CR2.dop beside Horse.CR2; test Lightroom separately with Horse.xmp beside Horse.CR2.
3. Import the fresh image or explicitly reload its sidecar metadata. Existing catalog edits may otherwise hide the sidecar changes.
4. Record whether the sidecar loads and whether orientation, master curve and saturation match the table. Preserve application-rewritten files separately for comparison.

Orientation values are absolute TIFF orientations, not incremental rotations. Unspecified properties are absent, not explicitly false.
BW means saturation -100, not Lightroom's Black & White treatment. BW off sets saturation 0.
Inversion on uses a full-range descending master curve; inversion off uses an identity curve.
Minimal DOP files intentionally contain no Settings.Base preset. Application acceptance is what these tests are intended to establish.
All files passed serialization/read-back checks for the three canonical properties; application import has not been verified.

## Variants

| Directory | Expected explicit settings |
| --- | --- |
| 00-empty | No explicit development or orientation properties. |
| 01-orientation-1 | Normal |
| 02-orientation-2 | Mirror horizontally |
| 03-orientation-3 | Rotate 180 degrees |
| 04-orientation-4 | Mirror vertically |
| 05-orientation-5 | Transpose |
| 06-orientation-6 | Rotate 90 degrees clockwise |
| 07-orientation-7 | Transverse |
| 08-orientation-8 | Rotate 90 degrees counterclockwise |
| 09-invert-on | Inverted master curve. |
| 10-invert-off | Explicit identity master curve. |
| 11-bw-on | Desaturation to -100. |
| 12-bw-off | Explicit saturation 0. |
| 13-neutral | Explicit normal orientation, identity curve and saturation 0. |
| 14-left-invert-false-bw-false | Rotate left; inversion False; BW desaturation False. |
| 15-left-invert-false-bw-true | Rotate left; inversion False; BW desaturation True. |
| 16-left-invert-true-bw-false | Rotate left; inversion True; BW desaturation False. |
| 17-left-invert-true-bw-true | Rotate left; inversion True; BW desaturation True. |

Machine-readable property values are in manifest.json.

Regenerate into a new directory with `python scripts/create_manual_sidecars.py OUTPUT_DIRECTORY` (installed package or PYTHONPATH=src required).

## Local RAW copies and Git

PhotoLab did not display the symbolic links during manual testing. Use independent
local copies instead; they also keep each variant isolated from the source image.

Run `python scripts/link_manual_sidecars.py --copy` to prepare copies for all variants.
This needs no administrator privileges. The script replaces only expected RAW
symlinks, preserves existing regular files and verifies each copy against the
fixture using SHA-256. Different existing files are reported without overwriting.

The local `Horse.CR2` copies are ignored by Git. Commit the sidecars, helper script,
.gitignore and the original `tests/fixtures/images/Horse.CR2` fixture, then run the
helper after cloning. Do not force-add the generated copies. Independent copies are the default, so `python scripts/link_manual_sidecars.py`
is sufficient. Use `--symlink` only for applications that support symbolic links;
existing regular files are never replaced by that mode.

## DOP structure investigation

Manual feedback: variants 00–08 were not visible in PhotoLab, while 09–17 worked.
Originally, 00–08 omitted Settings; 09–17 contained Settings.Version and development
Overrides. Both controls 18 and 19 subsequently loaded successfully in PhotoLab.
Variants 00–08 have now been repaired by adding Settings.Version = "21.3" only.
New minimal DOPs include this envelope automatically, without inventing corrections.

- 18-settings-version-only: empty baseline plus Settings.Version = "21.3".
- 19-settings-empty-overrides: the same plus Overrides = {}.

Both XMP files are empty baselines. Test whether PhotoLab displays the RAW in each
new directory. This separates structural requirements from development controls.

## IPTC, rating, labels and selection probes

| Directory | DOP ShouldProcess | Confirmed selection | Rating | Literal label | City / country |
| --- | --- | --- | --- | --- | --- |
| 20-selection-0-pick | 0 | Pick | 1 | Red | Prague / Czech Republic |
| 21-selection-1-reject | 1 | Reject | 5 | Green | Vienna / Austria |
| 22-selection-2-none | 2 | None | 0 | Yellow | Berlin / Germany |

Manually verified in PhotoLab 10.4: 0 = pick, 1 = reject, 2 = none.
The generator writes ShouldProcess through the canonical photo.selection API. XMP contains no
pick/reject flag and keeps rating independent of selection (never rating -1).

Each pair also includes title, headline, description, creator, copyright, credit,
source and instructions. Descriptions test Czech Unicode, a newline and XML
special characters. Exact expected property values are in manifest.json.
Lightroom label colors depend on the active label set: first compare the literal
Red/Green/Yellow label text, then the displayed color.

Generate these pairs after the base suite using
`python scripts/create_manual_metadata_sidecars.py` with PYTHONPATH=src or an
installed package, then run `python scripts/link_manual_sidecars.py` for RAW copies.
The generator refuses to overwrite existing test results.

## Isolated IPTC loading comparison

- 23-iptc-dop-only: image and DOP with all 30 mapped IPTC values; no XMP supplied.
- 24-iptc-dop-and-xmp: the same IPTC values in DOP plus the original Horse XMP.

Each generated DOP has fresh UUIDs. RAW copies are prepared with the standard
helper. Open each folder separately in PhotoLab and compare all IPTC fields.
Do not copy an XMP into 23 before testing. If PhotoLab creates one, record that
fact and preserve it separately for diagnosis. Existing catalog state and
metadata synchronization preferences can affect the result.

The earlier 20–22 probes included both DOP and XMP, so displayed IPTC values did
not establish that PhotoLab read them from DOP. The reported failing Horse.dop
contains all 30 IPTC values, identical to the PhotoLab-generated Horse fixture;
only category, supplemental categories and source were visible in the UI.
This observation is not evidence that the serialized values were missing.

PhotoLab's official documentation describes metadata read precedence and the
manual File > Metadata > Read from Image action:
https://userguides.dxo.com/en/photolab/menus-preferences-and-functions

### Confirmed manual result (2027-01-01)

The user tested both folders in PhotoLab 10.4:

| Variant | IPTC visible in PhotoLab |
| --- | --- |
| 23, RAW + DOP only | None |
| 24, RAW + DOP + XMP | All |

Both DOPs contain all 30 mapped IPTC fields. In this tested workflow, writing
those fields to DOP alone did not populate PhotoLab's IPTC UI; the matching XMP
was required. This establishes application loading behavior separately from
correct DOP serialization. It does not characterize every database state,
synchronization preference or virtual-copy workflow.

## Original versus generated DOP (25–28)

These controls use the user-supplied ac/Horse.CR2.dop (original) and
ac/Horse3.CR2.dop (generated). Each folder contains exactly one real Horse.CR2
copy and one Horse.CR2.dop, with no supplied XMP. Source files remain unchanged.

| Variant | Only intended difference |
| --- | --- |
| 25-iptc-original-alone | Exact original DOP, with original IPTC markers |
| 26-iptc-original-new-values | Same as 25; only IPTC values changed to the generated _LR_ markers |
| 27-iptc-original-minimal-settings | Same as 26; Settings reduced to Version = "21.3" |
| 28-iptc-generated-alone | Exact generated DOP under the conventional sidecar filename |

25 tests whether the known original still works alone, outside the mixed-DOP
folder. If 25 and 26 work, the new IPTC values and localized serialization are
accepted. If 27 fails, Settings content affects loading. If 27 works but 28 fails,
other item/source fields, identity or timestamps remain candidates.
Original UUIDs/timestamps are deliberately retained in 25–27 so changing identity
is not another uncontrolled edit. Existing catalog state may still affect these
results; record master/virtual-copy status and any XMP created by PhotoLab.
The 23/24 observation alone did not establish that DOP-only metadata loading is
universally unsupported. No production mapping changes are justified yet.

### Follow-up result and GPS sample (2027-01-01)

The user reported that all variants 25–28 display IPTC. Variant 28 lacked GPS
because those codecs were not implemented at generation time, not because
PhotoLab rejected those properties. The complete-Settings hypothesis is not
supported by these results. Database/cache state remains a hypothesis, and UUID
association alone was not isolated. Existing-DOP edits retain UUIDs and currently
also retain internal ModificationDate/Sidecar.Date; timestamp relevance needs a
separate controlled application test.

29-iptc-generated-with-gps contains a fresh minimal DOP and RAW copy, no XMP.
It includes latitude, longitude and altitude transferred from the Horse XMP.
Expected location is approximately 49.3166666944 N, 14.2333333056 E, altitude 499 m.
The original 28 is unchanged to retain the observed control.

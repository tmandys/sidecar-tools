# Multiple-file transfers and filename planning

The `transfer` command expands quoted globs itself on Windows and POSIX. `**`
recurses into subdirectories. Inputs are `.dop` or `.xmp` sidecars, not images.
Overlapping patterns are deduplicated and files are processed in sorted path order.

Use repeatable `--include 'iptc.*'` and `--exclude 'iptc.imageRating'` to filter
canonical property IDs within each file. Excludes win and protect destination
fields even with `--delete-missing`. The Python `transfer_batch` API accepts the
same `include` / `exclude` arguments as individual transfers. See
[property filter semantics](transfer.md#property-filters) for details.

```shell
# Preview all DOP sidecars, writing XMP beside each source when dry-run is removed.
sidecar-tools transfer dop-to-xmp "photos/**/*.dop" --create-missing --dry-run

# Write to a separate directory, preserving relative subdirectories.
sidecar-tools transfer dop-to-xmp "photos/**/*.dop" --target-dir exported --source-root photos --create-missing

# Explicit image extension when creating DOP sidecars from XMP.
sidecar-tools transfer xmp-to-dop "photos/**/*.xmp" --image-extension .CR2 --create-missing

# Multiple patterns, effective profile overrides and machine-readable report.
sidecar-tools transfer dop-to-xmp "set-a/*.dop" "set-b/*.dop" --target-dir exported --create-missing --target-override my-policy.json --format json
```

For cross-format directions, without `--target-dir`, each destination is beside
its source. Same-format directions require `--target-dir` and keep source filenames.
With that option,
files are placed directly in the target directory unless `--source-root` is also
specified. A source outside the supplied root is an error. Destination collisions
are checked for the entire selection before any write: two source images such as
`Photo.CR2.dop` and `Photo.NEF.dop` cannot both write `Photo.xmp`.

Naming rules:

| Source | Destination |
| --- | --- |
| `Photo.CR2.dop` | `Photo.xmp` |
| `Photo.jpg.dop` | `Photo.xmp` |
| `Photo.dop` | `Photo.xmp` |
| `Photo.xmp` with `--image-extension .CR2` | `Photo.CR2.dop` |
| `Photo.CR2.xmp` without an extension option | `Photo.CR2.dop` |
| `Photo.CR2.dop` in `dop-to-dop` | `Photo.CR2.dop` in the output directory |
| `Photo.xmp` in `xmp-to-xmp` | `Photo.xmp` in the output directory |

For `Photo.xmp` without `--image-extension`, an existing unique matching
`Photo.<extension>.dop` in the destination directory is reused. If none exists,
the image name is inferred from XMP or a uniquely matching image beside the source
(see [image filename inference](transfer.md#image-filename-inference)). Multiple
existing matching DOPs remain an error. Explicit `--image-extension` controls
pairing; `--image-name` can specify a complete image name for a single source and
takes priority when both options are given. It cannot be shared across multiple
sources. Inference and collision checks happen before any writes.
Unmatched patterns and inputs of the wrong sidecar type are errors.

The command accepts the same profile/override, `--item-index`, `--delete-missing`,
`--create-missing` and `--dry-run` options as `transfer`. XMP uses the Python
standard library and needs no third-party packages.

Profile detection runs independently for **every source and every existing
destination**. A batch may use different supported application/version profiles
for different pairs; the first file's profile is never reused as an inferred
batch-wide profile. A new destination uses the unique format default for its
extension. `--source-profile` and `--target-profile` take priority independently
and apply to all files on the selected side. Mapping override files are applied
after selection for each pair; an override targeting a different profile fails
that pair rather than being silently reused.

Each JSON `files` entry whose profile selection succeeded includes
`source_profile`, `target_profile`, `source_profile_selection`,
`target_profile_selection`, `source_overrides` and `target_overrides`. Selection
details contain the method and evidence. No single inferred profile is reported
for the entire batch. Selection failures produce per-file errors, following
`--continue-on-error` just like conversion failures, and leave the failed target
unchanged. Profile selection and overrides are checked before creating output
directories for the pair.

`--create-missing` also creates destination directories. A dry run performs no
directory or file writes. Without it, every destination sidecar must exist.
Missing source values preserve destination fields unless `--delete-missing` is set;
unsupported or unmapped fields are retained even with that option.

Filename planning is checked before writes, but conversion is per file. Each file
is replaced atomically; the whole batch is not a transaction. Processing stops on
the first conversion error unless `--continue-on-error` is supplied. The report
includes paths, per-file changes/errors, written counts and unprocessed counts.
Exit status is 0 for success, 1 for conversion failures, and 2 for invalid arguments
or a failed filename plan. Existing successful writes are not rolled back.

For exact individual paths, use `--target` or the legacy positional destination:

```shell
sidecar-tools transfer dop-to-xmp Photo.CR2.dop custom-name.xmp --create-missing
sidecar-tools transfer dop-to-xmp Photo.CR2.dop --target custom-name.xmp --create-missing
```

Python callers may also omit profiles:

```python
transfer_batch(["photos/**/*.dop"], direction="dop-to-xmp", create_missing=True)
```

When a source profile is omitted, `direction` is required for filename planning.
Existing calls supplying both profile objects remain explicit overrides.
When direction is omitted and both profiles are supplied, their formats determine
the direction, including same-format transfers.

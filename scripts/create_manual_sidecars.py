"""Generate and read back minimal sidecars for manual PhotoLab/Lightroom tests."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from sidecar_tools import dop, xmp
from sidecar_tools.mappings import get_profile
from sidecar_tools.properties import (
    ID_BW, ID_INVERT, ID_ORIENTATION, PropertyAccess, set_properties,
)
from sidecar_tools import create_sidecar


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=Path("manual-tests/minimal-sidecars"))
    args = parser.parse_args()
    variants = [("00-empty", {}, "No explicit development or orientation properties.")]
    orientations = (
        "Normal", "Mirror horizontally", "Rotate 180 degrees", "Mirror vertically",
        "Transpose", "Rotate 90 degrees clockwise", "Transverse", "Rotate 90 degrees counterclockwise",
    )
    for value, description in enumerate(orientations, 1):
        variants.append((f"{value:02}-orientation-{value}", {ID_ORIENTATION: value}, description))
    variants.extend([
        ("09-invert-on", {ID_INVERT: True}, "Inverted master curve."),
        ("10-invert-off", {ID_INVERT: False}, "Explicit identity master curve."),
        ("11-bw-on", {ID_BW: True}, "Desaturation to -100."),
        ("12-bw-off", {ID_BW: False}, "Explicit saturation 0."),
        ("13-neutral", {ID_ORIENTATION: 1, ID_INVERT: False, ID_BW: False}, "Explicit normal orientation, identity curve and saturation 0."),
    ])
    for invert, bw in ((False, False), (False, True), (True, False), (True, True)):
        variants.append((
            f"{len(variants):02}-left-invert-{str(invert).lower()}-bw-{str(bw).lower()}",
            {ID_ORIENTATION: 8, ID_INVERT: invert, ID_BW: bw},
            f"Rotate left; inversion {invert}; BW desaturation {bw}.",
        ))

    variants.extend([
        ("18-settings-version-only", {}, "DOP Settings.Version only; no development controls."),
        ("19-settings-empty-overrides", {}, "DOP Settings.Version and empty Overrides; no development controls."),
    ])

    # Refuse reuse so a rerun cannot overwrite manual application test results.
    args.output.mkdir(parents=True, exist_ok=False)
    dp, xp = get_profile("photolab-10.4"), get_profile("lightroom-6.14")
    manifest = []
    for name, properties, description in variants:
        folder = args.output / name
        folder.mkdir()
        document = create_sidecar(dp, image_name="Horse.CR2", scanned_at=datetime.now(timezone.utc), properties=properties).document
        if name in ("18-settings-version-only", "19-settings-empty-overrides"):
            settings = dop.Table([dop.Entry("Version", "21.3")])
            if name == "19-settings-empty-overrides":
                settings.entries.append(dop.Entry("Overrides", dop.Table()))
            document.root["Sidecar"]["Source"]["Items"].sequence()[0]["Settings"] = settings
        packet = set_properties(xmp.loads(), xp, properties).document
        dop_path, xmp_path = folder / "Horse.CR2.dop", folder / "Horse.xmp"
        dop.dump(document, dop_path)
        xmp.dump(packet, xmp_path)
        for parsed, profile in ((dop.load(dop_path), dp), (xmp.load(xmp_path), xp)):
            access = PropertyAccess(parsed, profile)
            for field_id in (ID_ORIENTATION, ID_INVERT, ID_BW):
                actual = access.get_prop(field_id)
                expected = properties.get(field_id)
                if actual != expected:
                    raise ValueError(f"{name} / {profile.id} / {field_id}: {actual!r} != {expected!r}")
        manifest.append({"directory": name, "properties": properties, "expected": description})

    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Minimal sidecar application tests", "",
        "Generated from scratch through sidecar-tools using photolab-10.4 and lightroom-6.14 profiles.",
        "The TestBW_pos.jpg.dop / TestBW_inverted.jpg.dop fixtures informed the recipes; their full presets are not copied.",
        "No image files are included or renamed. Every DOP names Horse.CR2 internally.", "",
        "## Manual procedure", "",
        "1. Use a disposable copy of a real Horse.CR2 image for each variant, preferably in a fresh directory.",
        "2. Test PhotoLab with Horse.CR2.dop beside Horse.CR2; test Lightroom separately with Horse.xmp beside Horse.CR2.",
        "3. Import the fresh image or explicitly reload its sidecar metadata. Existing catalog edits may otherwise hide the sidecar changes.",
        "4. Record whether the sidecar loads and whether orientation, master curve and saturation match the table. Preserve application-rewritten files separately for comparison.", "",
        "Orientation values are absolute TIFF orientations, not incremental rotations. Unspecified properties are absent, not explicitly false.",
        "BW means saturation -100, not Lightroom's Black & White treatment. BW off sets saturation 0.",
        "Inversion on uses a full-range descending master curve; inversion off uses an identity curve.",
        "Minimal DOP files intentionally contain no Settings.Base preset. Application acceptance is what these tests are intended to establish.",
        "All files passed serialization/read-back checks for the three canonical properties; application import has not been verified.", "",
        "## Variants", "", "| Directory | Expected explicit settings |", "| --- | --- |",
    ]
    lines.extend(f"| {name} | {description} |" for name, _, description in variants)
    lines.extend(["", "Machine-readable property values are in manifest.json.", "",
                  "Regenerate into a new directory with `python scripts/create_manual_sidecars.py OUTPUT_DIRECTORY` (installed package or PYTHONPATH=src required).", ""])
    (args.output / "README.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Created and verified {len(variants)} pairs in {args.output.resolve()}")


if __name__ == "__main__":
    main()

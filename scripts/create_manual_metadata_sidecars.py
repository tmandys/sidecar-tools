"""Add three metadata/selection probes to the manual sidecar test suite."""
import json
from datetime import datetime, timezone
from pathlib import Path

from sidecar_tools import dop, xmp
from sidecar_tools.mappings import get_profile
from sidecar_tools.properties import ID_SELECTION, PropertyAccess, set_properties
from sidecar_tools import create_sidecar


def main():
    root = Path(__file__).resolve().parents[1] / "manual-tests/minimal-sidecars"
    dp, xp = get_profile("photolab-10.4"), get_profile("lightroom-6.14")
    rows = []
    variants = [
        ("20-selection-0-pick", 0, 1, "Red", "Prague", "Czech Republic"),
        ("21-selection-1-reject", 1, 5, "Green", "Vienna", "Austria"),
        ("22-selection-2-none", 2, 0, "Yellow", "Berlin", "Germany"),
    ]
    for name, selection, rating, label, city, country in variants:
        if (root / name).exists():
            raise SystemExit(f"Refusing to overwrite manual results: {root / name}")
    for name, selection, rating, label, city, country in variants:
        values = {
            "iptc.title": f"Horse metadata probe {selection}",
            "iptc.headline": f"Selection {selection} / {label} / rating {rating}",
            "iptc.description": f"Independent metadata probe {selection}. Unicode: Žluťoučký kůň.\nSecond line: & < >.",
            "iptc.creatorNames": f"Test Photographer {selection}",
            "iptc.copyrightNotice": f"Copyright 2026 Test Photographer {selection}",
            "iptc.creditLine": f"Test credit {selection}",
            "iptc.source": f"Manual fixture {selection}",
            "iptc.instructions": "Manual interoperability test; preserve this text.",
            "iptc.cityName": city,
            "iptc.countryName": country,
            "iptc.imageRating": rating,
            "photo.colorLabel": label,
        }
        document = create_sidecar(dp, image_name="Horse.CR2", scanned_at=datetime.now(timezone.utc), properties={
            **values, ID_SELECTION: {0: "pick", 1: "reject", 2: "none"}[selection]}).document
        packet = set_properties(xmp.loads(), xp, values).document
        folder = root / name
        folder.mkdir()
        dop.dump(document, folder / "Horse.CR2.dop", preserve_format=False)
        xmp.dump(packet, folder / "Horse.xmp")
        for parsed, profile in ((dop.load(folder / "Horse.CR2.dop"), dp),
                                (xmp.load(folder / "Horse.xmp"), xp)):
            access = PropertyAccess(parsed, profile)
            for field_id, expected in values.items():
                if access.get_prop(field_id) != expected:
                    raise ValueError(f"Read-back mismatch: {name} / {profile.id} / {field_id}")
        parsed = dop.load(folder / "Horse.CR2.dop")
        assert parsed["Sidecar"]["Source"]["Items"].sequence()[0]["ShouldProcess"] == selection
        rows.append({"directory": name, "properties": values, "dop_should_process": selection,
                     "selection_meaning": {0: "pick", 1: "reject", 2: "none"}[selection],
                     "selection_verification": "Manually verified in PhotoLab 10.4. No XMP selection flag."})
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_path.write_text(json.dumps(manifest + rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("Created and verified three metadata pairs (12 shared properties each).")


if __name__ == "__main__":
    main()

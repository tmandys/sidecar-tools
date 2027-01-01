"""New-document fixtures built through the public profile-driven API."""
from datetime import datetime, timezone

from sidecar_tools import create_sidecar

SCANNED_AT = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def dop_document(profile, image_name, *, properties=None, invert=None, bw=None, orientation=None):
    values = dict(properties or {})
    for key, value in (("development.invert", invert), ("development.bw", bw),
                       ("photo.orientation", orientation)):
        if value is not None:
            if key in values and values[key] != value:
                raise ValueError(f"Conflicting fixture values for {key}")
            values[key] = value
    return create_sidecar(profile, image_name=image_name, scanned_at=SCANNED_AT,
                          properties=values).document

"""Timestamp bookkeeping for semantic XMP edits, separate from XML primitives."""
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import wraps

# Only metadata changes here: the image resource itself is never rewritten.
TIMESTAMPS = ('MetadataDate',)


def validate_timestamps(packet):
    from .xmp import XMP_NS
    for name in TIMESTAMPS:
        if packet.does_property_exist(XMP_NS, name):
            packet.get_property(XMP_NS, name)  # Reject duplicates/structured values before edits.


def mark_modified(packet):
    from .xmp import XMP_NS
    validate_timestamps(packet)
    now = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    for name in TIMESTAMPS:
        packet.set_property(XMP_NS, name, now)


@contextmanager
def track_changes(packet):
    from .xmp import dumps
    validate_timestamps(packet)
    before = dumps(packet)
    yield
    if dumps(packet) != before:
        mark_modified(packet)


def modifies_xmp(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with track_changes(self.document):
            return method(self, *args, **kwargs)
    return wrapped

"""Canonical property access shared by adapters, explicit edits and conversion.

Defaults apply only to absent values. Unsupported operations and values that
cannot be decoded raise errors; neither is evidence that a property is missing.
"""
from .mappings import get_catalog, get_profile
from ._dop_changes import track_item_changes
from ._xmp_changes import track_changes as track_xmp_changes

ID_ORIENTATION = "photo.orientation"
ID_INVERT = "development.invert"
ID_BW = "development.bw"
ID_RATING = "iptc.imageRating"
ID_LABEL = "photo.colorLabel"
ID_SELECTION = "photo.selection"
ID_GPS_LATITUDE = "photo.gpsLatitude"
ID_GPS_LONGITUDE = "photo.gpsLongitude"
ID_GPS_ALTITUDE = "photo.gpsAltitude"


class PropertyError(ValueError):
    pass


class UnsupportedPropertyError(PropertyError):
    pass


class PropertyReadError(PropertyError):
    pass


# Recipe implementations remain versioned application adapters. Register future
# recipes here; the catalog/profile selects them by codec, not by property name.
RECIPE_METHODS = {ID_INVERT: "write_invert", ID_BW: "write_bw"}
RECIPE_READERS = {ID_INVERT: "read_invert", ID_BW: "read_bw"}


class PropertyAccess:
    """Access one document through an effective (possibly overridden) profile."""

    def __init__(self, document, profile, *, item_index=0, catalog=None):
        from .transfer import _DopStore, _XmpStore, _validate_profile
        self.catalog = catalog or get_catalog()
        self.profile = _validate_profile(profile, self.catalog)
        self.document, self.item_index = document, item_index
        if type(item_index) is not int or item_index < 0 or (profile.format == "xmp" and item_index != 0):
            raise IndexError("item_index must select a DOP item or be zero for XMP")
        self.store = (_DopStore(document, self.profile, item_index) if profile.format == "dop"
                      else _XmpStore(document, self.profile))
        self.warnings = []

    def _binding(self, field_id):
        self.catalog.field(field_id)
        try:
            binding = self.profile.field(field_id)
        except KeyError as exc:
            raise UnsupportedPropertyError(f"{field_id}: not mapped in {self.profile.id}") from exc
        if not binding.enabled or binding.status in ("unverified", "preserve-only"):
            raise UnsupportedPropertyError(f"{field_id}: disabled or not implemented in {self.profile.id}")
        return binding

    def capabilities(self, field_id):
        """Return supported operations, respecting profile overrides."""
        from .transfer import CODECS
        binding = self._binding(field_id)
        supported = {"read", "write"} if binding.codec in RECIPE_METHODS or binding.codec in CODECS else set()
        return frozenset(binding.access) & supported

    def get_prop(self, field_id, default=None):
        from .transfer import MISSING, _property
        binding = self._binding(field_id)
        if "read" not in self.capabilities(field_id):
            raise PropertyReadError(f"{field_id}: reading is not supported by {self.profile.id}")
        try:
            if binding.codec in RECIPE_READERS:
                value = getattr(self._recipe_adapter(binding), RECIPE_READERS[binding.codec])(item_index=self.item_index)
                if value is None:
                    value = MISSING
            else:
                value = self.store.read(_property(binding, self.profile), binding, self.warnings)
        except (ValueError, KeyError, TypeError) as exc:
            raise PropertyReadError(f"{field_id}: cannot decode value: {exc}") from exc
        return default if value is MISSING else value

    def _recipe_adapter(self, binding):
        reference = get_profile('photolab-10.4' if self.profile.format == 'dop' else 'lightroom-6.14')
        expected = reference.field(binding.codec)
        if [(p.path, p.value_type) for p in binding.properties] != [(p.path, p.value_type) for p in expected.properties]:
            raise PropertyError(f"{binding.field_id}: compound recipe storage paths/types cannot be redirected")
        from .adapters import PhotoLab10, Lightroom6
        return PhotoLab10(self.document) if self.profile.format == 'dop' else Lightroom6(self.document)

    def set_prop(self, field_id, value):
        """Write one value in place. Use set_properties for transactional edits."""
        try:
            with (track_item_changes(self.document, self.item_index) if self.profile.format == 'dop' else track_xmp_changes(self.document)):
                self._set_prop(field_id, value)
        except PropertyError:
            raise
        except (ValueError, KeyError, TypeError) as exc:
            raise PropertyError(f"{field_id}: cannot write value: {exc}") from exc

    def _set_prop(self, field_id, value):
        from .transfer import _property, _validate_value, MISSING
        binding = self._binding(field_id)
        if "write" not in self.capabilities(field_id):
            raise UnsupportedPropertyError(f"{field_id}: writing is not supported by {self.profile.id}")
        if binding.codec in RECIPE_METHODS:
            if type(value) is not bool:
                raise PropertyError(f"{field_id}: expected a boolean")
            # Compound codecs have fixed semantics. Never silently ignore a path
            # override: a new recipe needs its own registered implementation.
            adapter = self._recipe_adapter(binding)
            getattr(adapter, RECIPE_METHODS[binding.codec])(value, item_index=self.item_index)
            return
        prop = _property(binding, self.profile)
        _validate_value(value, prop, binding)
        previous = self.store.read(prop, binding, self.warnings, target=True)
        if isinstance(previous, list) and len(previous) > 1:
            raise PropertyError(f"{field_id}: refusing to replace multiple values with a singleton")
        if previous is not MISSING and type(value) is type(previous) and value == previous:
            return
        self.store.write(prop, value, binding)


def set_properties(document, profile, values, *, item_index=0, catalog=None):
    """Apply ID/value pairs to a copy; failures leave the original untouched."""
    from . import dop, xmp
    from .transfer import TransferResult, MISSING
    access = PropertyAccess(document, profile, item_index=item_index, catalog=catalog)
    copy = access.store.clone().document
    target = PropertyAccess(copy, profile, item_index=item_index, catalog=access.catalog)
    result = TransferResult(copy)
    serialize = dop.dumps if profile.format == 'dop' else xmp.dumps
    for field_id, value in values.items():
        before_text = serialize(copy)
        readable = 'read' in target.capabilities(field_id)
        try:
            before = target.get_prop(field_id, MISSING) if readable else MISSING
        except PropertyReadError:
            # An explicit recipe write may replace an arbitrary previous curve.
            # The report must not misrepresent that previous value as False.
            if target.profile.field(field_id).codec not in RECIPE_METHODS:
                raise
            readable, before = False, MISSING
        target.set_prop(field_id, value)
        if serialize(copy) != before_text:
            result.changes.append({'field_id': field_id, 'operation': 'set',
                                   'before': None if before is MISSING else before,
                                   'before_readable': readable, 'after': value})
    result.warnings = list(dict.fromkeys(target.warnings))
    return result


def set_file(path, profile, values, *, create_missing=False, image_name=None,
             dry_run=False, item_index=0, catalog=None):
    """Set properties atomically in one sidecar, optionally creating it."""
    from pathlib import Path
    from . import dop, xmp
    from .transfer import _create_dop, _atomic_write
    if any(type(value) is not bool for value in (create_missing, dry_run)):
        raise PropertyError("create_missing and dry_run must be boolean")
    path = Path(path)
    if path.is_symlink():
        raise PropertyError("Destination must not be a symbolic link")
    previous = path.read_bytes() if path.exists() else None
    if previous is None:
        if not create_missing:
            raise FileNotFoundError(path)
        if profile.format == 'dop':
            name = image_name or (path.name[:-4] if path.suffix.lower() == '.dop' else '')
            if not image_name and not Path(name).suffix:
                raise PropertyError("Use image_name when the DOP filename lacks an image extension")
            document = _create_dop(profile, name)
        else:
            document = xmp.loads()
    else:
        text = previous.decode('utf-8-sig' if profile.format == 'xmp' else 'utf-8')
        if not text.strip():
            raise PropertyError("An empty file is not a valid sidecar")
        try:
            document = dop.loads(text) if profile.format == 'dop' else xmp.loads(text)
        except Exception as exc:
            raise PropertyError(f"Cannot parse {profile.format.upper()} sidecar: {exc}") from exc
    result = set_properties(document, profile, values, item_index=item_index, catalog=catalog)
    result.created = previous is None
    if result.created or result.changes:
        content = (dop.dumps(result.document) if profile.format == 'dop' else xmp.dumps(result.document)).encode('utf-8')
        if not dry_run:
            _atomic_write(path, content, previous)
            result.written = True
    return result


def get_file(path, profile=None, field_id=None, *, item_index=0, catalog=None):
    """Read one canonical ID or all enabled, implemented readable fields.

    Per-field errors remain in the report so a full listing can continue.
    Invalid files/profiles fail before listing. This operation never writes.
    """
    from pathlib import Path
    from . import dop, xmp
    from .transfer import MISSING
    from .mappings import MappingProfileError
    from .detection import resolve_profile
    profile, selection = resolve_profile(path, profile, catalog=catalog)
    path = Path(path)
    try:
        text = path.read_text(encoding='utf-8-sig' if profile.format == 'xmp' else 'utf-8')
        if not text.strip():
            raise PropertyError("An empty file is not a valid sidecar")
        document = dop.loads(text) if profile.format == 'dop' else xmp.loads(text)
        access = PropertyAccess(document, profile, item_index=item_index, catalog=catalog)
    except OSError:
        raise
    except Exception as exc:
        raise PropertyError(f"Cannot read {path}: {exc}") from exc
    if field_id is None:
        selected = []
        for binding in access.profile.fields:
            try:
                if 'read' in access.capabilities(binding.field_id):
                    selected.append(binding.field_id)
            except UnsupportedPropertyError:
                continue
    else:
        selected = [field_id]
    rows = []
    for selected_id in selected:
        row = {'field_id': selected_id}
        try:
            value = access.get_prop(selected_id, MISSING)
            if value is MISSING:
                row.update(status='missing', value=None)
            else:
                row.update(status='present', value=value)
        except (PropertyError, MappingProfileError) as exc:
            row.update(status='error', error=str(exc))
        rows.append(row)
    return {'path': str(path), 'profile': profile.id, 'item_index': item_index,
            'profile_selection': selection,
            'overrides': list(profile.applied_overrides),
            'fields': rows, 'failed': sum(row['status'] == 'error' for row in rows),
            'warnings': list(dict.fromkeys(access.warnings))}

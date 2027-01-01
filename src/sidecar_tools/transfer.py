"""Transactional, profile-driven metadata transfer between DOP and XMP sidecars.

XMP reads and writes use standard-library XML with profile-driven value validation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from fnmatch import fnmatchcase
import os
import json
from pathlib import Path
import re
import tempfile
from typing import Any
from uuid import uuid4
import xml.etree.ElementTree as ET

from . import dop, xmp
from .mappings import FieldBinding, MappingProfile, StorageProperty, get_catalog, loads_profile
from . import gps

RDF = "{" + xmp.RDF + "}"
LANG = "{" + xmp.XML + "}lang"
MISSING = object()
CODECS = {"text", "singleton-seq", "singleton-bag", "lang-alt-default", "rating-0-to-5", "literal-label", "orientation-enum", "dop-selection", "selection-enum"}
CODECS |= gps.GPS_CODECS
SELECTION_VALUES = {"pick": 0, "reject": 1, "none": 2}


class TransferError(ValueError):
    """No destination file was written because a transfer could not be completed."""


def _field_patterns(value, name):
    """Normalize a single glob or iterable of globs; never case-fold field IDs."""
    if isinstance(value, str):
        value = (value,)
    try:
        patterns = tuple(value)
    except TypeError as exc:
        raise TransferError(f"{name} must be a glob string or iterable of glob strings") from exc
    if any(not isinstance(pattern, str) or not pattern.strip() for pattern in patterns):
        raise TransferError(f"{name} must contain non-empty glob strings")
    return patterns


@dataclass
class TransferResult:
    document: Any
    changes: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    created: bool = False
    written: bool = False
    profile_info: dict = field(default_factory=dict)

    def to_dict(self):
        return {"changes": self.changes, "skipped": self.skipped, "warnings": self.warnings,
                "created": self.created, "written": self.written, **self.profile_info}


def _validate_profile(profile, catalog):
    # Validate direct Python callers as well as profiles loaded from JSON.
    return loads_profile(json.dumps(profile.to_dict()), catalog=catalog)


def _property(binding: FieldBinding, profile: MappingProfile) -> StorageProperty:
    if binding.codec not in CODECS:
        raise TransferError(f"Unsupported codec {binding.codec!r} for {binding.field_id}")
    if binding.codec in gps.GPS_CODECS:
        expected = ['decimal'] if profile.format == 'dop' else (
            ['rational', 'integer'] if binding.codec == 'altitude-and-reference' else ['gps-coordinate'])
        if [p.value_type for p in binding.properties] != expected:
            raise TransferError(f'{binding.field_id}: invalid GPS storage properties')
        return binding.properties[0]
    if len(binding.properties) != 1:
        raise TransferError(f"Codec {binding.codec} requires one storage property")
    prop = binding.properties[0]
    if binding.codec == "dop-selection" and profile.format != "dop":
        raise TransferError("The dop-selection codec requires DOP integer storage")
    expected = "integer" if binding.codec in ("rating-0-to-5", "orientation-enum", "dop-selection") else "text"
    if profile.format == "xmp":
        expected = {"singleton-seq": "seq-text", "singleton-bag": "bag-text",
                    "lang-alt-default": "lang-alt"}.get(binding.codec, expected)
    if prop.value_type != expected:
        raise TransferError(f"{binding.field_id}: {binding.codec} cannot use {prop.value_type} in {profile.format}")
    return prop


def _validate_value(value, prop, binding):
    if binding.codec in gps.GPS_CODECS:
        gps.validate(value, binding.codec)
        return
    if binding.codec in ("dop-selection", "selection-enum"):
        if not isinstance(value, str) or value not in SELECTION_VALUES:
            raise TransferError(f"{binding.field_id}: selection must be pick, reject or none")
        return
    if binding.codec == "orientation-enum":
        if type(value) is not int or not 1 <= value <= 8:
            raise TransferError(f"{binding.field_id}: orientation must be an integer from 1 to 8")
        return
    if binding.codec == "rating-0-to-5":
        if type(value) is not int or not 0 <= value <= 5:
            raise TransferError(f"{binding.field_id}: rating must be an integer from 0 to 5")
        return
    if not isinstance(value, str):
        raise TransferError(f"{binding.field_id}: expected a string")
    # XML 1.0 character validity, also checked before writing into DOP so that
    # a transfer does not produce strings that cannot subsequently enter XMP.
    if any(not (c in "\t\n\r" or 0x20 <= ord(c) <= 0xD7FF or 0xE000 <= ord(c) <= 0xFFFD
                or 0x10000 <= ord(c) <= 0x10FFFF) for c in value):
        raise TransferError(f"{binding.field_id}: invalid XML text character")
    limits = prop.constraints
    length = len(value.encode("utf-8")) if limits.get("length_unit") == "utf8-bytes" else len(value)
    for key, invalid in (("min_length", lambda n: length < n), ("max_length", lambda n: length > n)):
        if limits.get(key) is not None and invalid(limits[key]):
            raise TransferError(f"{binding.field_id}: {key}={limits[key]} violated (length {length})")
    if "allowed_lengths" in limits and length not in limits["allowed_lengths"]:
        raise TransferError(f"{binding.field_id}: length {length} is not allowed")


def _validate_count(prop, count):
    limits = prop.constraints
    if count < (limits.get("min_items") or 0) or (limits.get("max_items") is not None and count > limits["max_items"]):
        raise TransferError(f"{'/'.join(prop.path)}: cardinality constraints violated ({count} items)")


class _DopStore:
    def __init__(self, document, profile, item_index):
        self.document, self.profile, self.item_index = document, profile, item_index
        if type(item_index) is not int or item_index < 0:
            raise TransferError("item_index must be a non-negative integer")
        try:
            sidecar = document["Sidecar"]
            software = sidecar["Software"]
            if software not in {profile.application + " " + version for version in profile.versions}:
                raise TransferError(f"DOP software {software!r} does not match profile {profile.id}")
            if sidecar["Version"] not in profile.format_versions:
                raise TransferError("DOP sidecar version does not match profile")
            items = sidecar["Source"]["Items"].sequence()
            if item_index >= len(items) or not isinstance(items[item_index], dop.Table):
                raise TransferError("item_index must select an existing DOP item")
        except (KeyError, TypeError, AttributeError) as exc:
            raise TransferError("Malformed DOP sidecar structure") from exc

    def clone(self):
        return _DopStore(dop.loads(dop.dumps(self.document)), self.profile, self.item_index)

    def _parent(self, prop, create=False):
        # Restrict writes to the selected item, never Sidecar/Source bookkeeping.
        if prop.path[:4] != ("Sidecar", "Source", "Items", "*") or len(prop.path) < 5 or "*" in prop.path[4:]:
            raise TransferError("DOP transfer paths must address a field below Sidecar/Source/Items/*")
        node = self.document["Sidecar"]["Source"]["Items"].sequence()[self.item_index]
        for component in prop.path[4:-1]:
            try:
                child = node[component]
            except KeyError:
                if not create:
                    return None
                child = dop.Table()
                node[component] = child
            if not isinstance(child, dop.Table):
                raise TransferError(f"Expected a DOP table at {component}")
            node = child
        return node

    def read(self, prop, binding, warnings, *, target=False):
        node = self._parent(prop)
        if node is None:
            return MISSING
        try:
            value = node[prop.path[-1]]
        except KeyError:
            return MISSING
        # nil and empty strings are present, never evidence of deletion.
        if binding.codec in gps.GPS_CODECS:
            return gps.validate(value, binding.codec)
        if binding.codec == "dop-selection":
            if type(value) is not int or value not in SELECTION_VALUES.values():
                raise TransferError(f"{binding.field_id}: DOP selection must be integer 0, 1 or 2")
            value = next(name for name, code in SELECTION_VALUES.items() if code == value)
        if not target:
            _validate_value(value, prop, binding)
        return value

    def write(self, prop, value, binding):
        node = self._parent(prop, create=value is not MISSING)
        if node is None:
            return
        if value is MISSING:
            node.entries[:] = [e for e in node.entries if e.key != prop.path[-1]]
        else:
            node[prop.path[-1]] = (gps.validate(value, binding.codec) if binding.codec in gps.GPS_CODECS
                                  else SELECTION_VALUES[value] if binding.codec == "dop-selection" else value)


class _XmpStore:
    def __init__(self, document, profile):
        self.document, self.profile = document, profile

    def clone(self):
        # Serialize and parse to keep the destination independent of the source.
        return _XmpStore(xmp.loads(xmp.dumps(self.document)), self.profile)

    def _tag(self, component):
        prefix, separator, name = component.partition(":")
        if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9.-]*", name):
            raise TransferError(f"Unsupported XMP path component {component!r}")
        return "{" + self.profile.namespace(prefix) + "}" + name

    def _path(self, prop):
        parts = []
        for component in prop.path:
            self._tag(component)
            prefix, name = component.split(":")
            uri = self.profile.namespace(prefix)
            actual = self.document.register_namespace(uri, prefix).rstrip(":")
            parts.append(actual + ":" + name)
        return self.profile.namespace(prop.path[0].split(":")[0]), "/".join(parts)

    def _find(self, prop):
        root = ET.fromstring(xmp.dumps(self.document))
        descriptions = root.findall(f".//{RDF}RDF/{RDF}Description")
        if root.tag == RDF + "RDF":
            descriptions = root.findall(RDF + "Description")
        found = []
        for node in descriptions:
            for index, part in enumerate(prop.path):
                tag = self._tag(part)
                children = node.findall(tag)
                if len(children) + int(tag in node.attrib) > 1:
                    raise TransferError("Duplicate XMP property representation")
                if tag in node.attrib:
                    if index != len(prop.path) - 1:
                        raise TransferError("Scalar XMP property used as a structure")
                    found.append(node.attrib[tag])
                    break
                if not children:
                    break
                child = children[0]
                if index == len(prop.path) - 1:
                    found.append(child)
                    break
                nested = child.findall(RDF + "Description")
                if len(nested) > 1 or (nested and len(child) != 1):
                    raise TransferError("Ambiguous XMP structure")
                node = nested[0] if nested else child
                if RDF + "resource" in node.attrib:
                    raise TransferError("URI XMP property used as a structure")
                if node.text and node.text.strip():
                    raise TransferError("Expected an XMP structure")
                if any(c.tag in (RDF + "Alt", RDF + "Seq", RDF + "Bag", RDF + "value") for c in node):
                    raise TransferError("Expected an XMP structure, not an array or qualified value")
        if len(found) > 1:
            raise TransferError("Property occurs in multiple XMP descriptions")
        return found[0] if found else MISSING

    def _members(self, prop, value):
        container = {"lang-alt": "Alt", "seq-text": "Seq", "bag-text": "Bag"}[prop.value_type]
        if isinstance(value, str) or len(value) != 1 or value[0].tag != RDF + container:
            raise TransferError(f"Expected an XMP {container} for {'/'.join(prop.path)}")
        items = list(value[0])
        if any(li.tag != RDF + "li" or len(li) or RDF + "resource" in li.attrib for li in items):
            raise TransferError("Only arrays of literal text are supported")
        if prop.value_type == "lang-alt":
            languages = [li.get(LANG) for li in items]
            if any(not lang for lang in languages) or len(set(languages)) != len(languages):
                raise TransferError("Language alternatives must have unique xml:lang qualifiers")
        return items

    def read(self, prop, binding, warnings, *, target=False):
        value = self._find(prop)
        if binding.codec in gps.GPS_CODECS:
            def literal(raw):
                if isinstance(raw, str):
                    return raw.strip()
                if len(raw) or RDF + 'resource' in raw.attrib:
                    raise TransferError('Expected literal GPS value')
                return (raw.text or '').strip()
            if binding.codec == 'altitude-and-reference':
                reference = self._find(binding.properties[1])
                if value is MISSING:
                    if reference is not MISSING:
                        raise TransferError('GPSAltitudeRef without GPSAltitude')
                    return MISSING
                if reference is MISSING:
                    reference = '0'
                    warnings.append('GPSAltitudeRef absent; using EXIF default 0 (above sea level).')
                return gps.decode_altitude(literal(value), literal(reference))
            return MISSING if value is MISSING else gps.decode_coordinate(literal(value), binding.codec)
        if value is MISSING:
            return MISSING
        if prop.value_type in ("lang-alt", "seq-text", "bag-text"):
            items = self._members(prop, value)
            if not target:
                _validate_count(prop, len(items))
            if prop.value_type == "lang-alt":
                others = [li.get(LANG) for li in items if li.get(LANG) != "x-default"]
                if others:
                    warnings.append(f"{binding.field_id}: other languages are retained only in XMP: {', '.join(others)}")
                defaults = [li for li in items if li.get(LANG) == "x-default"]
                if not defaults:
                    if target:
                        return MISSING
                    # Present translations must not be interpreted as missing source.
                    raise TransferError(f"{binding.field_id}: language alternatives have no x-default")
                value = defaults[0].text or ""
            else:
                if len(items) != 1:
                    if target:
                        return [li.text or "" for li in items]
                    raise TransferError(f"{binding.field_id}: expected one array value, found {len(items)}; no values were discarded")
                value = items[0].text or ""
        elif not isinstance(value, str):
            if len(value) or RDF + "resource" in value.attrib:
                raise TransferError("Expected literal XMP text")
            value = value.text or ""
        if binding.codec == "orientation-enum":
            if not re.fullmatch(r"[1-8]", value):
                raise TransferError("XMP orientation must be 1..8")
            value = int(value)
        if binding.codec == "rating-0-to-5":
            if not re.fullmatch(r"[0-5]", value):
                raise TransferError("XMP rating must be 0..5")
            value = int(value)
        if not target:
            _validate_value(value, prop, binding)
        return value

    def write(self, prop, value, binding):
        if binding.codec in gps.GPS_CODECS:
            if value is MISSING:
                for part in binding.properties:
                    self.document.delete_property(*self._path(part))
            elif binding.codec == 'altitude-and-reference':
                for part, encoded in zip(binding.properties, gps.encode_altitude(value)):
                    self.document.set_property(*self._path(part), encoded)
            else:
                self.document.set_property(*self._path(prop), gps.encode_coordinate(value, binding.codec))
            return
        ns, path = self._path(prop)
        old = self._find(prop)
        if prop.value_type == "lang-alt":
            items = [] if old is MISSING else self._members(prop, old)
            if value is not MISSING and hasattr(self.document, "xmpptr"):
                languages = {li.get(LANG): li.text or "" for li in items}
                languages["x-default"] = value
                xmp._check_languages(languages)
            index = next((i for i, li in enumerate(items, 1) if li.get(LANG) == "x-default"), None)
            if value is MISSING:
                if index is not None:
                    self.document.delete_property(ns, path if len(items) == 1 else f"{path}[{index}]")
            elif index is not None:
                # SetLocalizedText also changes equal translations; an indexed
                # assignment updates only x-default and preserves qualifiers.
                self.document.set_array_item(ns, path, index, value)
            else:
                self.document.set_localized_text(ns, path, "", "x-default", value)
                # SetLocalizedText may synchronize an existing sole language.
                # Restore its original value after creating x-default.
                after = self._members(prop, self._find(prop))
                for li in items:
                    position = next(i for i, entry in enumerate(after, 1) if entry.get(LANG) == li.get(LANG))
                    self.document.set_array_item(ns, path, position, li.text or "")
        elif value is MISSING:
            self.document.delete_property(ns, path)
        elif prop.value_type in ("seq-text", "bag-text"):
            if old is not MISSING and self._members(prop, old):
                self.document.set_array_item(ns, path, 1, value)
            else:
                options = {"prop_value_is_array": True}
                if prop.value_type == "seq-text":
                    options["prop_array_is_ordered"] = True
                self.document.append_array_item(ns, path, value, array_options=options)
        else:
            self.document.set_property(ns, path, str(value))
        if value is not MISSING and prop.value_type in ("lang-alt", "seq-text", "bag-text"):
            _validate_count(prop, len(self._members(prop, self._find(prop))))


def transfer_documents(source, target, source_profile: MappingProfile, target_profile: MappingProfile,
                       *, delete_missing=False, item_index=0, catalog=None, exclude_fields=(),
                       include=(), exclude=()) -> TransferResult:
    """Apply supported bindings to a copy of target, leaving both inputs intact.

    Present source values win. Missing source values leave targets unchanged
    unless delete_missing=True. Only shared, enabled, supported bindings qualify
    for either operation. Ambiguous values abort the whole transfer.
    """
    if type(delete_missing) is not bool:
        raise TransferError("delete_missing must be boolean")
    catalog = catalog or get_catalog()
    source_profile = _validate_profile(source_profile, catalog)
    target_profile = _validate_profile(target_profile, catalog)
    def store(document, profile):
        return _DopStore(document, profile, item_index) if profile.format == "dop" else _XmpStore(document, profile)
    src, dst = store(source, source_profile), store(target, target_profile)
    result = TransferResult(target)
    include, exclude = _field_patterns(include, "include"), _field_patterns(exclude, "exclude")
    target_fields = {b.field_id: b for b in target_profile.fields}
    source_fields = {b.field_id: b for b in source_profile.fields}
    field_ids = dict.fromkeys((*source_fields, *target_fields))
    for kind, patterns in (("include", include), ("exclude", exclude)):
        for pattern in patterns:
            if not any(fnmatchcase(field_id, pattern) for field_id in field_ids):
                result.warnings.append(f"{kind} pattern {pattern!r} matches no field IDs in these profiles")
    planned = []
    recipe_updates = {}
    for field_id in field_ids:
        if field_id in exclude_fields:
            result.skipped.append({"field_id": field_id, "reason": "explicit-destination-value"})
            continue
        if include and not any(fnmatchcase(field_id, pattern) for pattern in include):
            result.skipped.append({"field_id": field_id, "reason": "not-included"})
            continue
        if any(fnmatchcase(field_id, pattern) for pattern in exclude):
            result.skipped.append({"field_id": field_id, "reason": "excluded"})
            continue
        a, b = source_fields.get(field_id), target_fields.get(field_id)
        if a is None or b is None:
            result.skipped.append({"field_id": field_id, "reason": "not-mapped-on-both-sides"})
            continue
        if not a.enabled or not b.enabled:
            result.skipped.append({"field_id": field_id, "reason": "disabled"})
            continue
        if a.status in ("unverified", "preserve-only") or b.status in ("unverified", "preserve-only"):
            result.skipped.append({"field_id": field_id, "reason": "unsupported-or-unverified"})
            continue
        if "read" not in a.access or "write" not in b.access:
            result.skipped.append({"field_id": field_id, "reason": "unsupported-read-or-write"})
            continue
        from .properties import RECIPE_METHODS, PropertyAccess, PropertyReadError
        if a.codec in RECIPE_METHODS or b.codec in RECIPE_METHODS:
            if a.codec != b.codec:
                raise TransferError(f"{field_id}: incompatible recipe codecs")
            access = PropertyAccess(source, source_profile,
                                    item_index=item_index if source_profile.format == 'dop' else 0, catalog=catalog)
            try:
                value = access.get_prop(field_id, MISSING)
            except PropertyReadError as exc:
                result.skipped.append({"field_id": field_id, "reason": "unreadable-source-recipe"})
                result.warnings.append(str(exc))
                continue
            if value is MISSING:
                # Deleting recipe components could expose inherited settings or
                # disable unrelated corrections. Never infer a False/reset value.
                result.skipped.append({"field_id": field_id, "reason": "missing-source-recipe-preserved"})
                continue
            target_access = PropertyAccess(target, target_profile,
                item_index=item_index if target_profile.format == 'dop' else 0, catalog=catalog)
            try:
                if target_access.get_prop(field_id, MISSING) is value:
                    continue
            except PropertyReadError:
                pass  # The known source intent explicitly replaces the target recipe.
            recipe_updates[field_id] = value
            continue
        try:
            source_prop, target_prop = _property(a, source_profile), _property(b, target_profile)
            value = src.read(source_prop, a, result.warnings)
            if value is MISSING and not delete_missing:
                result.skipped.append({"field_id": field_id, "reason": "missing-source"})
                continue
            if value is not MISSING:
                _validate_value(value, target_prop, b)
            previous = dst.read(target_prop, b, result.warnings, target=True)
            if value is not MISSING and isinstance(previous, list) and len(previous) > 1:
                raise TransferError("Refusing to replace multiple target values with a singleton")
            if value is MISSING and previous is MISSING or type(value) is type(previous) and value == previous:
                continue
            planned.append((target_prop, value, b))
            result.changes.append({"field_id": field_id, "operation": "delete" if value is MISSING else "set",
                                   "before": None if previous is MISSING else previous,
                                   "after": None if value is MISSING else value})
        except (ValueError, KeyError, TypeError) as exc:
            raise TransferError(f"{field_id}: {exc}") from exc
    result.warnings = list(dict.fromkeys(result.warnings))
    # Validate the entire plan before modifying even the cloned destination.
    try:
        copy = dst.clone()
        for prop, value, binding in planned:
            copy.write(prop, value, binding)
        if recipe_updates:
            from .properties import set_properties
            edited = set_properties(copy.document, target_profile, recipe_updates,
                                    item_index=item_index if target_profile.format == 'dop' else 0, catalog=catalog)
            copy.document = edited.document
            result.changes.extend(edited.changes)
            result.warnings.extend(edited.warnings)
        if target_profile.format == 'dop' and result.changes:
            from ._dop_changes import mark_modified
            mark_modified(copy.document, item_index)
        elif target_profile.format == 'xmp' and result.changes:
            from ._xmp_changes import mark_modified
            mark_modified(copy.document)
    except Exception as exc:
        raise TransferError(f"Could not apply transfer to a destination copy: {exc}") from exc
    result.document = copy.document
    return result


def _create_dop(profile: MappingProfile, image_name: str) -> dop.Document:
    """Build the internal minimal DOP envelope; public creation uses create_sidecar."""
    if profile.format != "dop" or len(profile.versions) != 1 or len(profile.format_versions) != 1:
        raise TransferError("DOP creation requires a profile with one application and sidecar version")
    if not image_name or "/" in image_name or "\\" in image_name or image_name in (".", ".."):
        raise TransferError("image_name must be an image filename without directories")
    def table(**values):
        return dop.Table([dop.Entry(key, value) for key, value in values.items()])
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    # PhotoLab requires the settings envelope even for metadata-only sidecars.
    item = table(Name=image_name, Uuid=str(uuid4()).upper(), CreationDate=now, ModificationDate=now,
                 IPTC=dop.Table(), Settings=table(Version="21.3"))
    source = table(Items=dop.Table([dop.Entry(None, item)]), Uuid=str(uuid4()).upper())
    document = dop.Document(table(Sidecar=table(Date=now, Software=profile.application + " " + profile.versions[0],
                                               Source=source, Version=profile.format_versions[0])))
    return document


def _atomic_write(path: Path, content: bytes, previous: bytes | None):
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if previous is None:
            # Atomic create without overwriting a file another process created.
            if os.name == "nt":
                # Windows rename fails when the destination already exists.
                os.rename(temporary, path)
            else:
                os.link(temporary, path)
        else:
            if path.read_bytes() != previous:
                raise TransferError("Destination changed during transfer; refusing to overwrite it")
            os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def transfer_files(source: str | Path, target: str | Path, source_profile: MappingProfile | str | None = None,
                   target_profile: MappingProfile | str | None = None, *, delete_missing=False, create_missing=False,
                   dry_run=False, item_index=0, image_name=None, catalog=None, invert=None, bw=None,
                   properties=None, source_overrides=(), target_overrides=(), direction=None,
                   include=(), exclude=()) -> TransferResult:
    """Transfer explicit sidecar paths, creating only the target when opted in.

    The source must exist, even with create_missing=True. Existing files are
    replaced atomically only after the entire conversion and serialization pass.
    """
    source, target = Path(source), Path(target)
    if invert is not None and type(invert) is not bool:
        raise TransferError("invert must be boolean")
    if bw is not None:
        if type(bw) is not bool:
            raise TransferError("bw must be boolean")
    if any(type(value) is not bool for value in (delete_missing, create_missing, dry_run)):
        raise TransferError("delete_missing, create_missing and dry_run must be boolean")
    if source.resolve() == target.resolve() or (source.exists() and target.exists() and os.path.samefile(source, target)):
        raise TransferError("Source and target must be different files")
    from .detection import resolve_transfer_profiles
    source_profile, target_profile, profile_info = resolve_transfer_profiles(
        source, target, source_profile, target_profile, source_overrides=source_overrides,
        target_overrides=target_overrides, catalog=catalog, create_missing=create_missing, direction=direction)
    source_bytes = source.read_bytes()
    previous = target.read_bytes() if target.exists() else None
    if previous is None and not create_missing:
        raise FileNotFoundError(f"Destination does not exist: {target}; enable create_missing to create it")
    if target.is_symlink():
        raise TransferError("Destination must not be a symbolic link")
    def parse(data, profile):
        text = data.decode("utf-8-sig") if profile.format == "xmp" else data.decode("utf-8")
        if not text.strip():
            raise TransferError("An empty file is not a valid metadata source or destination")
        try:
            return dop.loads(text) if profile.format == "dop" else xmp.loads(text)
        except Exception as exc:
            raise TransferError(f"Cannot parse {profile.format.upper()} document: {exc}") from exc
    src = parse(source_bytes, source_profile)
    if previous is not None:
        dst = parse(previous, target_profile)
    elif target_profile.format == "xmp":
        dst = xmp.loads()
    else:
        from .image_names import infer_image_name
        name, evidence = infer_image_name(source, target=target, image_name=image_name,
                                         packet=src if source_profile.format == "xmp" else None)
        profile_info['image_name_selection'] = evidence
        if item_index != 0:
            raise TransferError("A new DOP has only item_index=0")
        dst = _create_dop(target_profile, name)
    from .properties import set_properties, ID_INVERT, ID_BW
    updates = dict(properties or {})
    for field_id, value in ((ID_INVERT, invert), (ID_BW, bw)):
        if value is not None:
            if field_id in updates and updates[field_id] != value:
                raise TransferError(f"Conflicting explicit values for {field_id}")
            updates[field_id] = value
    result = transfer_documents(src, dst, source_profile, target_profile, delete_missing=delete_missing,
                                item_index=item_index, catalog=catalog, exclude_fields=updates,
                                include=include, exclude=exclude)
    result.created = previous is None
    result.profile_info = profile_info
    if updates:
        try:
            edited = set_properties(result.document, target_profile, updates,
                                    item_index=item_index if target_profile.format == "dop" else 0,
                                    catalog=catalog)
        except ValueError as exc:
            raise TransferError(str(exc)) from exc
        result.document = edited.document
        result.changes.extend(edited.changes)
        result.warnings.extend(edited.warnings)
    if result.created and target_profile.format == "dop":
        result.warnings.append("Created a minimal DOP without a full development preset.")
    if result.changes or result.created:
        text = dop.dumps(result.document) if target_profile.format == "dop" else xmp.dumps(result.document)
        if not dry_run:
            _atomic_write(target, text.encode("utf-8"), previous)
            result.written = True
    return result

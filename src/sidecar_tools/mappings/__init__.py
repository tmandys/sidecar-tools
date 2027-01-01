"""Canonical metadata fields, versioned storage profiles and explicit overrides.

Profiles are data, not executable converters. No image or metadata file is
modified by these APIs. Unsupported fields remain visible in profile comparisons.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from importlib.resources import files
import json
from pathlib import Path
from typing import Any


class MappingProfileError(ValueError):
    """Invalid catalog, profile, override or unknown identifier."""


def _object(value, required, optional=()):
    if not isinstance(value, dict):
        raise MappingProfileError("Expected a JSON object")
    missing = set(required) - value.keys()
    extra = value.keys() - set(required) - set(optional)
    if missing or extra:
        raise MappingProfileError(f"Invalid keys: missing={sorted(missing)}, unknown={sorted(extra)}")
    return value


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise MappingProfileError("Expected a non-empty string")
    return value


def _strings(value, allow_empty=False):
    if not isinstance(value, list) or (not allow_empty and not value):
        raise MappingProfileError("Expected a string array")
    return tuple(_text(item) for item in value)


def _pairs(value):
    if not isinstance(value, dict):
        raise MappingProfileError("Expected a string mapping")
    return tuple((_text(key), _text(item)) for key, item in value.items())


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise MappingProfileError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _json(source):
    try:
        data = json.loads(source, object_pairs_hook=_unique_pairs)
    except json.JSONDecodeError as exc:
        raise MappingProfileError(str(exc)) from exc
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise MappingProfileError("Only schema_version 1 is supported")
    return data


def _constraints(value):
    _object(value, {"evidence"}, {"min_length", "max_length", "allowed_lengths", "length_unit",
                                "min_items", "max_items", "vocabulary", "notes"})
    if value["evidence"] not in ("unknown", "standard", "verified", "user"):
        raise MappingProfileError("Invalid constraint evidence")
    for name in ("min_length", "max_length", "min_items", "max_items"):
        item = value.get(name)
        if item is not None and (type(item) is not int or item < 0):
            raise MappingProfileError(f"{name} must be a non-negative integer or null")
    for low, high in (("min_length", "max_length"), ("min_items", "max_items")):
        if value.get(low) is not None and value.get(high) is not None and value[low] > value[high]:
            raise MappingProfileError(f"{low} exceeds {high}")
    if any(name in value for name in ("min_length", "max_length", "allowed_lengths")):
        if value.get("length_unit") not in ("characters", "utf8-bytes"):
            raise MappingProfileError("Length constraints require characters or utf8-bytes")
    if "allowed_lengths" in value:
        lengths = value["allowed_lengths"]
        if (not isinstance(lengths, list) or not lengths
                or any(type(n) is not int or n < 0 for n in lengths)):
            raise MappingProfileError("allowed_lengths must contain non-negative integers")
        if any((value.get("min_length") is not None and n < value["min_length"])
               or (value.get("max_length") is not None and n > value["max_length"]) for n in lengths):
            raise MappingProfileError("allowed_lengths conflicts with length bounds")
    for name in ("vocabulary", "notes"):
        if name in value:
            _text(value[name])
    return deepcopy(value)


@dataclass(frozen=True)
class FieldDefinition:
    id: str
    label: str
    logical_type: str
    description: str | None
    constraints: dict[str, Any]
    description_source: str | None = None
    standard: dict[str, Any] | None = None


@dataclass(frozen=True)
class FieldCatalog:
    id: str
    fields: tuple[FieldDefinition, ...]

    def field(self, field_id: str) -> FieldDefinition:
        for field in self.fields:
            if field.id == field_id:
                return field
        raise MappingProfileError(f"Unknown canonical field ID: {field_id}")

    def to_dict(self):
        return {"schema_version": 1, "id": self.id, "fields": [
            {"id": f.id, "label": f.label, "logical_type": f.logical_type,
             "description": f.description, "constraints": deepcopy(f.constraints),
             "description_source": f.description_source, "standard": deepcopy(f.standard)} for f in self.fields]}


@dataclass(frozen=True)
class StorageProperty:
    path: tuple[str, ...]
    value_type: str
    constraints: dict[str, Any]
    observed_lengths: tuple[int, ...]

    def to_dict(self):
        return {"path": list(self.path), "value_type": self.value_type,
                "constraints": deepcopy(self.constraints), "observed_lengths": list(self.observed_lengths)}


@dataclass(frozen=True)
class FieldBinding:
    field_id: str
    properties: tuple[StorageProperty, ...]
    codec: str
    status: str
    enabled: bool
    notes: str
    access: tuple[str, ...] = ("read", "write")

    def to_dict(self):
        return {"field_id": self.field_id, "properties": [p.to_dict() for p in self.properties],
                "codec": self.codec, "status": self.status, "enabled": self.enabled, "notes": self.notes,
                "access": list(self.access)}


@dataclass(frozen=True)
class MappingProfile:
    id: str
    catalog_id: str
    application: str
    versions: tuple[str, ...]
    format: str
    format_versions: tuple[str, ...]
    namespaces: tuple[tuple[str, str], ...]
    policies: tuple[tuple[str, str], ...]
    fixtures: tuple[str, ...]
    fields: tuple[FieldBinding, ...]
    applied_overrides: tuple[str, ...] = ()

    def field(self, field_id: str) -> FieldBinding:
        for binding in self.fields:
            if binding.field_id == field_id:
                return binding
        raise KeyError(field_id)

    def namespace(self, prefix: str) -> str:
        return dict(self.namespaces)[prefix]

    def to_dict(self):
        return {"schema_version": 1, "id": self.id, "catalog_id": self.catalog_id,
                "application": self.application, "versions": list(self.versions), "format": self.format,
                "format_versions": list(self.format_versions), "namespaces": dict(self.namespaces),
                "policies": dict(self.policies), "fixtures": list(self.fixtures),
                "fields": [binding.to_dict() for binding in self.fields],
                "applied_overrides": list(self.applied_overrides)}


def loads_catalog(source: str) -> FieldCatalog:
    data = _json(source)
    _object(data, {"schema_version", "id", "fields"})
    if not isinstance(data["fields"], list) or not data["fields"]:
        raise MappingProfileError("Catalog must contain fields")
    result = []
    ids = set()
    for item in data["fields"]:
        _object(item, {"id", "label", "logical_type", "description", "constraints"},
                {"description_source", "standard"})
        field_id = _text(item["id"])
        if field_id in ids:
            raise MappingProfileError(f"Duplicate field ID: {field_id}")
        ids.add(field_id)
        description = item["description"]
        if description is not None:
            _text(description)
        description_source = item.get("description_source")
        if description_source is not None:
            _text(description_source)
        standard = item.get("standard")
        if standard is not None and not isinstance(standard, dict):
            raise MappingProfileError("standard must be an object or null")
        result.append(FieldDefinition(field_id, _text(item["label"]), _text(item["logical_type"]),
                                      description, _constraints(item["constraints"]), description_source, deepcopy(standard)))
    return FieldCatalog(_text(data["id"]), tuple(result))


def get_catalog() -> FieldCatalog:
    reference = files(__package__).joinpath("data/vendor/iptc-pmd-techreference_2025.1.json")
    return catalog_from_iptc(reference.read_text(encoding="utf-8-sig"), version="2025.1")


def catalog_from_iptc(source: str, *, version: str, source_url: str | None = None) -> FieldCatalog:
    """Import official TechReference data at runtime, retaining its original IDs.

    Standard helptext populates description, with attribution. IIM byte limits
    stay in standard metadata and never become XMP/application length limits.
    Project fields outside IPTC are merged from the small bundled supplement.
    """
    version = _text(version)
    source_url = source_url or f"https://iptc.org/std/photometadata/specification/iptc-pmd-techreference_{version}.json"
    try:
        reference = json.loads(source, object_pairs_hook=_unique_pairs)
    except json.JSONDecodeError as exc:
        raise MappingProfileError(str(exc)) from exc
    if not isinstance(reference, dict) or not all(isinstance(reference.get(k), dict) for k in ("ipmd_top", "ipmd_struct")):
        raise MappingProfileError("Expected an IPTC TechReference with ipmd_top and ipmd_struct objects")
    definitions = []

    def add(field_id, item, path):
        if not isinstance(item, dict):
            raise MappingProfileError(f"Invalid IPTC property definition: {path}")
        kind = "lang-alt" if item.get("dataformat") == "AltLang" else _text(item.get("datatype"))
        if item.get("propoccurrence") == "multi":
            kind += "-list"
        helptext = item.get("helptext") or None
        if helptext is not None:
            _text(helptext)
        constraints = {"evidence": "standard"}
        if field_id in ("iptc.countryCode", "iptc.struct.Location.countryCode"):
            constraints.update({"allowed_lengths": [2, 3], "length_unit": "characters",
                                "vocabulary": "ISO 3166-1 alpha-2 or alpha-3",
                                "notes": "Semantic vocabulary rule from the IPTC specification; not an application UI limit."})
        definitions.append(FieldDefinition(field_id, _text(item.get("label") or item.get("name")), kind,
            helptext, constraints, source_url if helptext else None,
            {"authority": "IPTC", "version": version, "source": source_url, "path": path,
             "license": "CC-BY-4.0", "description_kind": "helptext" if helptext else None,
             "xmp_id": item.get("XMPid"), "datatype": item["datatype"], "dataformat": item.get("dataformat"),
             "occurrence": item.get("propoccurrence"), "iim_id": item.get("IIMid"),
             "iim_max_bytes": item.get("IIMmaxbytes")}))

    for key, item in reference["ipmd_top"].items():
        add("iptc." + key, item, "ipmd_top/" + key)
    for structure, members in reference["ipmd_struct"].items():
        if not isinstance(members, dict):
            raise MappingProfileError(f"Invalid IPTC structure: {structure}")
        for key, item in members.items():
            # AltLang uses language placeholders and a note, not named fields.
            if structure == "AltLang" and isinstance(item, str):
                continue
            add("iptc.struct." + structure + "." + key, item, "ipmd_struct/" + structure + "/" + key)
    supplement = loads_catalog(files(__package__).joinpath("data/catalog.json").read_text(encoding="utf-8"))
    ids = {field.id for field in definitions}
    if len(ids) != len(definitions) or any(field.id in ids for field in supplement.fields):
        raise MappingProfileError("Duplicate field ID while merging IPTC and project fields")
    return FieldCatalog(supplement.id, tuple(definitions) + supplement.fields)


def load_iptc_reference(path: str | Path, *, version: str, source_url: str | None = None) -> FieldCatalog:
    return catalog_from_iptc(Path(path).read_text(encoding="utf-8-sig"), version=version, source_url=source_url)


def load_catalog(path: str | Path) -> FieldCatalog:
    return loads_catalog(Path(path).read_text(encoding="utf-8-sig"))


def loads_profile(source: str, *, catalog: FieldCatalog | None = None) -> MappingProfile:
    catalog = catalog or get_catalog()
    data = _json(source)
    _object(data, {"schema_version", "id", "catalog_id", "application", "versions", "format", "format_versions",
                   "namespaces", "policies", "fixtures", "fields"}, {"applied_overrides"})
    if data["catalog_id"] != catalog.id:
        raise MappingProfileError("Profile references a different field catalog")
    if data["format"] not in ("dop", "xmp"):
        raise MappingProfileError("Unsupported storage format")
    namespaces = _pairs(data["namespaces"])
    prefixes = dict(namespaces)
    if not isinstance(data["fields"], list) or not data["fields"]:
        raise MappingProfileError("Profile must contain field bindings")
    bindings, ids, paths = [], set(), set()
    for raw in data["fields"]:
        _object(raw, {"field_id", "properties", "codec", "status", "enabled", "notes"}, {"access"})
        access = _strings(raw.get("access", ["read", "write"]), allow_empty=True)
        if len(set(access)) != len(access) or set(access) - {"read", "write"}:
            raise MappingProfileError("access must contain unique read/write capabilities")
        field_id = _text(raw["field_id"])
        catalog.field(field_id)
        if field_id in ids:
            raise MappingProfileError(f"Duplicate field binding: {field_id}")
        ids.add(field_id)
        if raw["status"] not in ("implemented", "proposed", "unverified", "preserve-only"):
            raise MappingProfileError(f"Invalid binding status: {raw['status']!r}")
        if type(raw["enabled"]) is not bool:
            raise MappingProfileError("enabled must be boolean")
        if not isinstance(raw["properties"], list) or not raw["properties"]:
            raise MappingProfileError("Binding must contain storage properties")
        properties = []
        for prop in raw["properties"]:
            _object(prop, {"path", "value_type", "constraints", "observed_lengths"})
            path = _strings(prop["path"])
            resolved = []
            for component in path:
                if data["format"] == "xmp":
                    prefix, separator, name = component.partition(":")
                    if not separator or prefix not in prefixes or not name or ":" in name:
                        raise MappingProfileError(f"Invalid or undeclared XMP name: {component}")
                    resolved.append((prefixes[prefix], name))
                else:
                    resolved.append(component)
            resolved = tuple(resolved)
            if raw["enabled"] and any(resolved[:len(existing)] == existing
                                      or existing[:len(resolved)] == resolved for existing in paths):
                raise MappingProfileError(f"Overlapping enabled storage path: {path}")
            if raw["enabled"]:
                paths.add(resolved)
            lengths = prop["observed_lengths"]
            if not isinstance(lengths, list) or any(type(n) is not int or n < 0 for n in lengths):
                raise MappingProfileError("observed_lengths must contain non-negative integers")
            properties.append(StorageProperty(path, _text(prop["value_type"]), _constraints(prop["constraints"]), tuple(lengths)))
        bindings.append(FieldBinding(field_id, tuple(properties), _text(raw["codec"]), raw["status"],
                                     raw["enabled"], _text(raw["notes"]), access))
    return MappingProfile(_text(data["id"]), catalog.id, _text(data["application"]), _strings(data["versions"]),
                          data["format"], _strings(data["format_versions"], True), namespaces,
                          _pairs(data["policies"]), _strings(data["fixtures"], True), tuple(bindings),
                          _strings(data.get("applied_overrides", []), True))


def load_profile(path: str | Path, *, catalog: FieldCatalog | None = None) -> MappingProfile:
    return loads_profile(Path(path).read_text(encoding="utf-8-sig"), catalog=catalog)


def list_profiles() -> tuple[str, ...]:
    return tuple(sorted(resource.name[:-5] for resource in files(__package__).joinpath("data/profiles").iterdir()
                        if resource.name.endswith(".json")))


def get_profile(profile_id: str, *, catalog: FieldCatalog | None = None) -> MappingProfile:
    if profile_id not in list_profiles():
        raise MappingProfileError(f"Unknown profile: {profile_id}")
    resource = files(__package__).joinpath("data/profiles", profile_id + ".json")
    profile = loads_profile(resource.read_text(encoding="utf-8"), catalog=catalog)
    if profile.id != profile_id:
        raise MappingProfileError("Profile ID does not match its filename")
    return profile


def _merge(base, patch):
    result = deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def apply_override(profile: MappingProfile, override: dict, *, catalog: FieldCatalog | None = None,
                   origin: str = "user") -> MappingProfile:
    """Merge fields by canonical ID, validate the result, and leave the base intact.

    Objects merge recursively; arrays replace in full. Null is a value, never a
    delete marker. Disable a binding with enabled=false. Overrides cannot rename
    profiles, alter version claims, or load executable conversion code.
    """
    _object(override, {"schema_version", "profile", "fields"}, {"namespaces"})
    if type(override["schema_version"]) is not int or override["schema_version"] != 1:
        raise MappingProfileError("Only override schema_version 1 is supported")
    if override["profile"] != profile.id:
        raise MappingProfileError("Override targets a different profile")
    if not isinstance(override["fields"], dict):
        raise MappingProfileError("Override fields must be keyed by canonical field ID")
    catalog = catalog or get_catalog()
    data = profile.to_dict()
    bindings = {binding["field_id"]: binding for binding in data["fields"]}
    for field_id, patch in override["fields"].items():
        catalog.field(field_id)
        _object(patch, set(), {"properties", "codec", "status", "enabled", "notes", "access"})
        bindings[field_id] = _merge(bindings.get(field_id, {"field_id": field_id}), patch)
    data["fields"] = list(bindings.values())
    if "namespaces" in override:
        data["namespaces"].update(dict(_pairs(override["namespaces"])))
    data["applied_overrides"].append(_text(origin))
    return loads_profile(json.dumps(data), catalog=catalog)


def load_override(profile: MappingProfile, path: str | Path, *, catalog: FieldCatalog | None = None) -> MappingProfile:
    return apply_override(profile, _json(Path(path).read_text(encoding="utf-8-sig")), catalog=catalog, origin=str(path))


def compare_profiles(source: MappingProfile, target: MappingProfile, *, catalog: FieldCatalog | None = None) -> dict:
    catalog = catalog or get_catalog()
    if source.catalog_id != catalog.id or target.catalog_id != catalog.id:
        raise MappingProfileError("Profiles must use the same canonical catalog")
    left = {f.field_id: f for f in source.fields}
    right = {f.field_id: f for f in target.fields}
    rows = []
    for definition in catalog.fields:
        a, b = left.get(definition.id), right.get(definition.id)
        if a is None and b is None:
            continue
        state = ("disabled" if (a and not a.enabled) or (b and not b.enabled) else
                 "mapped" if a and b else "source-only" if a else "target-only")
        rows.append({"field_id": definition.id, "logical_type": definition.logical_type, "state": state,
                     "source": a.to_dict() if a else None, "target": b.to_dict() if b else None})
    return {"catalog_id": catalog.id, "source": source.id, "target": target.id,
            "source_overrides": list(source.applied_overrides), "target_overrides": list(target.applied_overrides),
            "note": "Mapped means a shared field ID, not an implemented or lossless conversion.", "fields": rows}


def _table(rows):
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    return "\n".join(" | ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip() for row in rows)


def format_catalog(catalog: FieldCatalog) -> str:
    return _table([("Field ID", "Logical type", "Label")] + [(f.id, f.logical_type, f.label) for f in catalog.fields])


def format_table(profile: MappingProfile) -> str:
    rows = [("Field ID", "Storage path", "Type", "Length", "Status", "Enabled", "Access", "Codec")]
    for binding in profile.fields:
        for prop in binding.properties:
            limits = prop.constraints
            length = str(limits.get("max_length")) if limits.get("max_length") is not None else "unknown"
            if "allowed_lengths" in limits:
                length = ",".join(map(str, limits["allowed_lengths"]))
            if "length_unit" in limits:
                length += " " + limits["length_unit"]
            length += " (" + limits["evidence"] + ")"
            rows.append((binding.field_id, "/".join(prop.path), prop.value_type, length, binding.status,
                         str(binding.enabled).lower(), "/".join(binding.access) or "none", binding.codec))
    return profile.id + "\nTransfer supports documented codecs; unverified/preserve-only bindings are skipped.\n\n" + _table(rows)


def format_comparison(comparison: dict) -> str:
    def path(binding):
        return ", ".join("/".join(prop["path"]) for prop in binding["properties"]) if binding else "-"
    return comparison["note"] + "\n\n" + _table(
        [("Field ID", "State", "Source", "Target")] +
        [(row["field_id"], row["state"], path(row["source"]), path(row["target"])) for row in comparison["fields"]])

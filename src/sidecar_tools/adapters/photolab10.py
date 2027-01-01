"""Metadata paths observed in the supplied PhotoLab 10.4 / sidecar 21.0."""

import re
from decimal import Decimal

from ..dop import Document, Entry, Table, Value
from ..metadata import Metadata
from .base import SidecarAdapter, validate_orientation
from .._dop_changes import modifies_dop


class UnsupportedVersionError(ValueError):
    pass


def _table(value: Value, path: str) -> Table:
    if not isinstance(value, Table):
        raise ValueError(f"Expected table at {path}")
    return value


def _optional(table: Table, key: str) -> Value:
    try:
        return table[key]
    except KeyError:
        return None


class PhotoLab10(SidecarAdapter):
    """Explicit adapter; never infer compatibility from the parser succeeding.

    Select a Source.Items entry explicitly when working with virtual copies.
    Actual edits refresh ModificationDate and Sidecar.Date, preserving identity.
    """

    profile_id = "photolab-10.4"

    def __init__(self, document: Document, *, profile=None, catalog=None):
        if profile is not None and profile.format != "dop":
            raise ValueError("PhotoLab10 requires a DOP profile")
        self.profile, self.catalog = profile, catalog
        self.document = document
        self.sidecar = _table(document["Sidecar"], "Sidecar")
        self.version = self.sidecar["Version"]
        self.software = self.sidecar["Software"]
        if (self.version != "21.0" or not isinstance(self.software, str)
                or not re.fullmatch(r"DxO PhotoLab 10(?:\.\d+)*", self.software)):
            raise UnsupportedVersionError(
                f"Unsupported sidecar/software: {self.version!r} / {self.software!r}")
        source = _table(self.sidecar["Source"], "Sidecar.Source")
        self.items = [_table(value, "Sidecar.Source.Items[]") for value in
                      _table(source["Items"], "Sidecar.Source.Items").sequence()]

    def read_metadata(self, *, item_index: int = 0) -> Metadata:
        item = self._item(item_index)
        return Metadata(rating=_optional(item, "Rating"), color_label=_optional(item, "ColorLabel"))

    @modifies_dop
    def write_metadata(self, metadata: Metadata, *, item_index: int = 0) -> None:
        item = self._item(item_index)
        # Check duplicate keys before making either update.
        for key in ("Rating", "ColorLabel"):
            _optional(item, key)
        if metadata.rating is not None:
            item["Rating"] = metadata.rating
        if metadata.color_label is not None:
            item["ColorLabel"] = metadata.color_label

    def _item(self, index: int) -> Table:
        if type(index) is not int or not 0 <= index < len(self.items):
            raise IndexError("item_index must select an existing Source.Items entry")
        return self.items[index]

    def read_orientation(self, *, item_index: int = 0) -> int | None:
        item = self._item(item_index)
        try:
            value = item["Orientation"]
        except KeyError:
            return None
        return validate_orientation(value)

    @modifies_dop
    def write_orientation(self, orientation: int, *, item_index: int = 0) -> None:
        self._item(item_index)["Orientation"] = validate_orientation(orientation)

    def _development(self, item_index):
        item = self._item(item_index)
        try:
            settings = _table(item["Settings"], "Settings")
        except KeyError:
            return {}
        if settings["Version"] != "21.3":
            raise UnsupportedVersionError("Reading development settings requires version 21.3")
        result = {}
        for layer in ("Base", "Overrides"):
            try:
                table = _table(settings[layer], "Settings." + layer)
            except KeyError:
                continue
            # Resolve top-level settings. An override structure replaces the
            # base structure; do not guess recursive inheritance of its members.
            for entry in table.entries:
                if entry.key in result and layer == "Base":
                    raise ValueError(f"Duplicate base setting: {entry.key}")
                # Table lookup detects duplicates within either layer.
                result[entry.key] = table[entry.key]
        return result

    @staticmethod
    def _numeric(value):
        return type(value) is int or (isinstance(value, Decimal) and value.is_finite())

    def read_invert(self, *, item_index: int = 0) -> bool | None:
        values = self._development(item_index)
        keys = ("ToneCurveActive", "ToneCurveMasterPoints", "ToneCurveMasterGamma")
        if not any(key in values for key in keys):
            return None
        active = values.get("ToneCurveActive")
        if type(active) is not bool:
            raise ValueError("Missing or invalid tone-curve activation")
        if not active:
            return False
        gamma = values.get("ToneCurveMasterGamma")
        if not self._numeric(gamma) or gamma != 1:
            raise ValueError("Unknown master-curve gamma")
        points = _table(values.get("ToneCurveMasterPoints"), "ToneCurveMasterPoints").sequence()
        if not all(self._numeric(point) for point in points):
            raise ValueError("Invalid master-curve coordinates")
        if points == [0, 0, 1, 1]:
            return False
        if points in ([0, 1, 1, 0], [Decimal("0.015"), 1, Decimal("0.99"), 0]):
            return True
        raise ValueError("Unrecognized master tone curve")

    def read_bw(self, *, item_index: int = 0) -> bool | None:
        values = self._development(item_index)
        keys = ("HSLActive", "ColorGradingActive", "HSLMaster")
        if not any(key in values for key in keys):
            return None
        flags = [values[key] for key in keys[:2] if key in values]
        if any(type(flag) is not bool for flag in flags):
            raise ValueError("Invalid HSL/colour-grading activation")
        if values.get("HSLActive") is False:
            return False
        if len(flags) != 2 or not all(flags):
            raise ValueError("Missing or conflicting HSL/colour-grading activation")
        master = _table(values.get("HSLMaster"), "HSLMaster")
        hue, saturation = master["Hue"], master["Saturation"]
        if not self._numeric(hue) or hue != 0:
            raise ValueError("Unrecognized HSL master hue")
        if not self._numeric(saturation) or saturation not in (-100, 0):
            raise ValueError("Unrecognized HSL master saturation")
        return saturation == -100

    @modifies_dop
    def write_invert(self, invert: bool, *, item_index: int = 0) -> None:
        """Set a linear master curve for negative (True) or positive (False).

        Explicitly replaces master-curve points and gamma, preserving other
        development settings. This is not a colour-negative film conversion.
        """
        if type(invert) is not bool:
            raise ValueError("invert must be boolean")
        item = self._item(item_index)
        settings_value = _optional(item, "Settings")
        settings = Table() if settings_value is None else _table(settings_value, "Settings")
        version = _optional(settings, "Version")
        if version is not None and version != "21.3":
            raise UnsupportedVersionError(f"Unsupported development settings version: {version!r}")
        overrides_value = _optional(settings, "Overrides")
        overrides = Table() if overrides_value is None else _table(overrides_value, "Settings.Overrides")
        # Validate all modified keys before mutating the document.
        for key in ("ToneCurveMasterPoints", "ToneCurveMasterGamma", "ToneCurveActive"):
            _optional(overrides, key)
        points = (0, 1, 1, 0) if invert else (0, 0, 1, 1)
        overrides["ToneCurveMasterPoints"] = Table([Entry(None, number) for number in points])
        overrides["ToneCurveMasterGamma"] = 1
        overrides["ToneCurveActive"] = True
        settings["Overrides"] = overrides
        settings["Version"] = "21.3"
        item["Settings"] = settings

    @modifies_dop
    def write_bw(self, bw: bool, *, item_index: int = 0) -> None:
        """Apply the supplied DxO HSL desaturation recipe to one virtual copy.

        Set master hue to zero and saturation to -100 (BW) or zero (reset),
        enabling HSL and colour grading. Preserve other HSL members/settings.
        """
        if type(bw) is not bool:
            raise ValueError("bw must be boolean")
        item = self._item(item_index)
        settings_value = _optional(item, "Settings")
        settings = Table() if settings_value is None else _table(settings_value, "Settings")
        version = _optional(settings, "Version")
        if version is not None and version != "21.3":
            raise UnsupportedVersionError(f"Unsupported development settings version: {version!r}")
        overrides_value = _optional(settings, "Overrides")
        overrides = Table() if overrides_value is None else _table(overrides_value, "Settings.Overrides")
        master_value = _optional(overrides, "HSLMaster")
        master = Table() if master_value is None else _table(master_value, "Settings.Overrides.HSLMaster")
        # Validate all modified keys before changing any existing tables.
        for key in ("ColorGradingActive", "HSLActive"):
            _optional(overrides, key)
        for key in ("Hue", "Saturation"):
            _optional(master, key)
        master["Hue"] = 0
        master["Saturation"] = -100 if bw else 0
        overrides["ColorGradingActive"] = True
        overrides["HSLMaster"] = master
        overrides["HSLActive"] = True
        settings["Overrides"] = overrides
        settings["Version"] = "21.3"
        item["Settings"] = settings

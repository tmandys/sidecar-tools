"""Camera Raw process 6.7 master-curve inversion and desaturation recipes."""

import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation

from ..xmp import CAMERA_RAW, RDF, dumps
from .photolab10 import UnsupportedVersionError
from .base import SidecarAdapter, validate_orientation
from .. import xmp
from ..metadata import Metadata
from .._xmp_changes import modifies_xmp


class Lightroom6(SidecarAdapter):
    """Explicit development operations, separate from generic XMP and IPTC."""

    profile_id = "lightroom-6.14"

    def __init__(self, packet, *, profile=None, catalog=None):
        if profile is not None and profile.format != "xmp":
            raise ValueError("Lightroom6 requires an XMP profile")
        self.profile, self.catalog = profile, catalog
        self.document = packet
        self.packet = packet

    @staticmethod
    def _item(index):
        if type(index) is not int or index != 0:
            raise IndexError("XMP supports only item_index=0")

    def read_metadata(self, *, item_index: int = 0) -> Metadata:
        self._item(item_index)
        return xmp.read_metadata(self.packet)

    def write_metadata(self, metadata: Metadata, *, item_index: int = 0) -> None:
        self._item(item_index)
        xmp.write_metadata(self.packet, metadata)

    def read_orientation(self, *, item_index: int = 0) -> int | None:
        self._item(item_index)
        if not self.packet.does_property_exist(xmp.TIFF, "Orientation"):
            return None
        value = self.packet.get_property(xmp.TIFF, "Orientation")
        if value not in tuple(str(n) for n in range(1, 9)):
            raise ValueError("XMP orientation must be a TIFF integer from 1 to 8")
        return int(value)

    @modifies_xmp
    def write_orientation(self, orientation: int, *, item_index: int = 0) -> None:
        self._item(item_index)
        self.packet.set_property(xmp.TIFF, "Orientation", str(validate_orientation(orientation)))

    def _check_process_version(self, *, required=False):
        if self.packet.does_property_exist(CAMERA_RAW, "ProcessVersion"):
            if self.packet.get_property(CAMERA_RAW, "ProcessVersion") != "6.7":
                raise UnsupportedVersionError("Reading development settings requires process 6.7")
        elif required:
            raise ValueError("Missing Camera Raw process version")

    @staticmethod
    def _number(text):
        try:
            number = Decimal(text.strip())
        except (InvalidOperation, AttributeError) as exc:
            raise ValueError("Invalid numeric development value") from exc
        if not number.is_finite():
            raise ValueError("Non-finite development value")
        return number

    def read_bw(self, *, item_index: int = 0) -> bool | None:
        self._item(item_index)
        if not self.packet.does_property_exist(CAMERA_RAW, "Saturation"):
            return None
        self._check_process_version()
        saturation = self._number(self.packet.get_property(CAMERA_RAW, "Saturation"))
        if saturation not in (-100, 0):
            raise ValueError("Unrecognized Camera Raw saturation")
        return saturation == -100

    def read_invert(self, *, item_index: int = 0) -> bool | None:
        self._item(item_index)
        if not self.packet.does_property_exist(CAMERA_RAW, "ToneCurvePV2012"):
            if any(self.packet.does_property_exist(CAMERA_RAW, name) for name in
                   ("ToneCurveName", "ToneCurveName2012", "ToneCurve")):
                raise ValueError("Named or legacy curve without explicit PV2012 master points")
            return None
        self._check_process_version(required=True)
        for name in ("ToneCurveName", "ToneCurveName2012"):
            if self.packet.does_property_exist(CAMERA_RAW, name):
                if self.packet.get_property(CAMERA_RAW, name) != "Custom":
                    raise ValueError("Conflicting tone-curve preset name")
        root = ET.fromstring(dumps(self.packet))
        rdf = root if root.tag == "{" + RDF + "}RDF" else root.find("{" + RDF + "}RDF")
        curves = rdf.findall("{" + RDF + "}Description/{" + CAMERA_RAW + "}ToneCurvePV2012")
        if len(curves) != 1:
            raise ValueError("Ambiguous master tone curve")
        curve = curves[0]
        if (curve.attrib or len(curve) != 1 or curve[0].tag != "{" + RDF + "}Seq"
                or curve[0].attrib or len(curve[0]) != 2):
            raise ValueError("Expected a two-point master-curve sequence")
        points = []
        for node in curve[0]:
            if node.tag != "{" + RDF + "}li" or node.attrib or len(node):
                raise ValueError("Invalid master-curve point")
            coordinates = (node.text or "").split(",")
            if len(coordinates) != 2:
                raise ValueError("Expected two coordinates per master-curve point")
            points.append(tuple(self._number(text) for text in coordinates))
        if points == [(0, 0), (255, 255)]:
            return False
        if points == [(0, 255), (255, 0)]:
            return True
        raise ValueError("Unrecognized PV2012 master curve")

    @modifies_xmp
    def write_bw(self, bw: bool, *, item_index: int = 0) -> None:
        """Set saturation to -100 (BW) or 0, independently of inversion.

        False resets saturation; it does not restore a previous custom value.
        Other colour treatments and development settings are preserved.
        """
        self._item(item_index)
        if type(bw) is not bool:
            raise ValueError("bw must be boolean")
        packet, ns = self.packet, CAMERA_RAW
        if packet.does_property_exist(ns, "ProcessVersion"):
            version = packet.get_property(ns, "ProcessVersion")
            if version != "6.7":
                raise UnsupportedVersionError(f"Unsupported Camera Raw process version: {version!r}")
        if packet.does_property_exist(ns, "Saturation"):
            packet.get_property(ns, "Saturation")  # Refuse non-literal representations.
        packet.set_property(ns, "Saturation", "-100" if bw else "0")

    @modifies_xmp
    def write_invert(self, invert: bool, *, item_index: int = 0) -> None:
        """Replace the PV2012 master curve; preserve existing RGB curves.

        Missing process version and RGB curves receive the defaults from the
        supported process 6.7 recipe. This does not remove a film colour mask.
        """
        self._item(item_index)
        if type(invert) is not bool:
            raise ValueError("invert must be boolean")
        packet, ns = self.packet, CAMERA_RAW
        # Validate scalar representations and property uniqueness before edits.
        for name in ("ProcessVersion", "ToneCurveName", "ToneCurveName2012"):
            if packet.does_property_exist(ns, name):
                value = packet.get_property(ns, name)
                if name == "ProcessVersion" and value != "6.7":
                    raise UnsupportedVersionError(f"Unsupported Camera Raw process version: {value!r}")
        names = ["ToneCurvePV2012" + suffix for suffix in ("", "Red", "Green", "Blue")]
        present = {name: packet.does_property_exist(ns, name) for name in names}
        points = ("0, 255", "255, 0") if invert else ("0, 0", "255, 255")
        root = ET.fromstring(dumps(packet))
        rdf = root if root.tag == "{" + RDF + "}RDF" else root.find("{" + RDF + "}RDF")
        curve = rdf.find("{" + RDF + "}Description/{" + ns + "}ToneCurvePV2012")
        matching = (curve is not None and not curve.attrib and len(curve) == 1
                    and curve[0].tag == "{" + RDF + "}Seq" and not curve[0].attrib
                    and len(curve[0]) == 2
                    and all(node.tag == "{" + RDF + "}li" and not node.attrib
                            and not len(node) and node.text == point
                            for node, point in zip(curve[0], points)))
        packet.set_property(ns, "ProcessVersion", "6.7")
        packet.set_property(ns, "ToneCurveName", "Custom")
        if packet.does_property_exist(ns, "ToneCurveName2012"):
            packet.set_property(ns, "ToneCurveName2012", "Custom")
        for name in names:
            if name == "ToneCurvePV2012" and matching:
                continue
            if name != "ToneCurvePV2012" and present[name]:
                continue
            if present[name]:
                packet.delete_property(ns, name)
            for point in points if name == "ToneCurvePV2012" else ("0, 0", "255, 255"):
                packet.append_array_item(ns, name, point,
                                         {"prop_value_is_array": True, "prop_array_is_ordered": True})

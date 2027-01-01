"""Namespace URIs and preferred prefixes owned by the XMP document library.

These constants describe XML vocabulary, not application support. Profiles can
still bind custom namespaces or use different prefixes for the same URI.
"""
from types import MappingProxyType

XML = "http://www.w3.org/XML/1998/namespace"
XMLNS = "http://www.w3.org/2000/xmlns/"
XMP_META = "adobe:ns:meta/"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
DC = "http://purl.org/dc/elements/1.1/"
XMP = "http://ns.adobe.com/xap/1.0/"
XMP_RIGHTS = "http://ns.adobe.com/xap/1.0/rights/"
XMP_MM = "http://ns.adobe.com/xap/1.0/mm/"
PHOTOSHOP = "http://ns.adobe.com/photoshop/1.0/"
TIFF = "http://ns.adobe.com/tiff/1.0/"
EXIF = "http://ns.adobe.com/exif/1.0/"
EXIF_AUX = "http://ns.adobe.com/exif/1.0/aux/"
IPTC_CORE = "http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/"
IPTC_EXT = "http://iptc.org/std/Iptc4xmpExt/2008-02-29/"
PLUS = "http://ns.useplus.org/ldf/xmp/1.0/"
LIGHTROOM = "http://ns.adobe.com/lightroom/1.0/"
LIGHTCRAFT = "http://ns.lightcraft.app/lc/1.0/"
CAMERA_RAW = "http://ns.adobe.com/camera-raw-settings/1.0/"
RESOURCE_EVENT = "http://ns.adobe.com/xap/1.0/sType/ResourceEvent#"

# Retain the original public spelling as an alias.
XMP_NS = XMP

NAMESPACES = MappingProxyType({
    "xml": XML, "x": XMP_META, "rdf": RDF, "dc": DC, "xmp": XMP,
    "xmpRights": XMP_RIGHTS, "xmpMM": XMP_MM, "photoshop": PHOTOSHOP,
    "tiff": TIFF, "exif": EXIF, "aux": EXIF_AUX, "Iptc4xmpCore": IPTC_CORE,
    "Iptc4xmpExt": IPTC_EXT, "plus": PLUS, "lr": LIGHTROOM,
    "crs": CAMERA_RAW, "stEvt": RESOURCE_EVENT, "lc": LIGHTCRAFT,
})
PREFERRED_PREFIXES = MappingProxyType({uri: prefix for prefix, uri in NAMESPACES.items()})

__all__ = ["XML", "XMLNS", "XMP_META", "RDF", "DC", "XMP", "XMP_NS",
           "XMP_RIGHTS", "XMP_MM", "PHOTOSHOP", "TIFF", "EXIF", "EXIF_AUX",
           "IPTC_CORE", "IPTC_EXT", "PLUS", "LIGHTROOM", "LIGHTCRAFT", "CAMERA_RAW",
           "RESOURCE_EVENT", "NAMESPACES"]

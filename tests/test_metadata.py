from pathlib import Path
import unittest

from sidecar_tools.dop import dumps, load, loads
from sidecar_tools.adapters import PhotoLab10, UnsupportedVersionError
from sidecar_tools.metadata import Metadata
from sidecar_tools import xmp

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "photolab" / "10.4" / "Test01.jpg.dop"


class FakePacket:
    """Test the mapping contract independently of XML serialization."""

    def __init__(self):
        self.properties = {}

    def does_property_exist(self, namespace, name):
        return (namespace, name) in self.properties

    def get_property(self, namespace, name):
        return self.properties[(namespace, name)]

    def set_property(self, namespace, name, value):
        self.properties[(namespace, name)] = value


class MetadataTests(unittest.TestCase):
    def test_fixture_to_xmp_and_back(self):
        document = load(FIXTURE)
        adapter = PhotoLab10(document)
        packet = FakePacket()
        packet.set_property("other", "Keep", "untouched")
        xmp.write_metadata(packet, adapter.read_metadata(item_index=0))
        self.assertEqual(packet.get_property(xmp.XMP_NS, "Rating"), "0")
        self.assertEqual(packet.get_property(xmp.XMP_NS, "Label"), "Yellow")
        packet.set_property(xmp.XMP_NS, "Rating", "5")
        packet.set_property(xmp.XMP_NS, "Label", "Green")
        adapter.write_metadata(xmp.read_metadata(packet), item_index=0)
        expected = FIXTURE.read_bytes().replace(b"Rating = 0,", b"Rating = 5,").replace(
            b'ColorLabel = "Yellow",', b'ColorLabel = "Green",')
        expected_document = loads(expected.decode())
        expected_document['Sidecar']['Date'] = document['Sidecar']['Date']
        expected_document['Sidecar']['Source']['Items'].sequence()[0]['ModificationDate'] = document['Sidecar']['Source']['Items'].sequence()[0]['ModificationDate']
        self.assertEqual(dumps(document), dumps(expected_document))
        self.assertEqual(packet.get_property("other", "Keep"), "untouched")

    def test_missing_fields_do_not_clear_existing_values(self):
        adapter = PhotoLab10(load(FIXTURE))
        adapter.write_metadata(Metadata(), item_index=0)
        self.assertEqual(adapter.read_metadata(item_index=0), Metadata(0, "Yellow"))
        packet = FakePacket()
        xmp.write_metadata(packet, Metadata(4, "Blue"))
        xmp.write_metadata(packet, Metadata())
        self.assertEqual(xmp.read_metadata(packet), Metadata(4, "Blue"))

    def test_zero_and_empty_label_are_explicit_updates(self):
        packet = FakePacket()
        xmp.write_metadata(packet, Metadata(0, ""))
        self.assertEqual(xmp.read_metadata(packet), Metadata(0, ""))
        adapter = PhotoLab10(load(FIXTURE))
        adapter.write_metadata(xmp.read_metadata(packet), item_index=0)
        self.assertEqual(adapter.read_metadata(item_index=0), Metadata(0, ""))

    def test_absent_xmp_values(self):
        self.assertEqual(xmp.read_metadata(FakePacket()), Metadata())

    def test_unsupported_version_still_parses(self):
        document = load(FIXTURE)
        document["Sidecar"]["Version"] = "99.0"
        self.assertEqual(loads(dumps(document)), document)
        with self.assertRaises(UnsupportedVersionError):
            PhotoLab10(document)

    def test_unknown_software(self):
        document = load(FIXTURE)
        document["Sidecar"]["Software"] = "DxO PhotoLab 11.0"
        with self.assertRaises(UnsupportedVersionError):
            PhotoLab10(document)

    def test_explicit_item_selection(self):
        adapter = PhotoLab10(load(FIXTURE))
        for index in [-1, 1, True]:
            with self.subTest(index=index), self.assertRaises(IndexError):
                adapter.read_metadata(item_index=index)

    def test_invalid_rating(self):
        for rating in [-1, 6, True, 2.5, "3"]:
            with self.subTest(rating=rating), self.assertRaises(ValueError):
                Metadata(rating=rating)
        packet = FakePacket()
        for raw in ["-1", "3.5", "bad", "6"]:
            packet.set_property(xmp.XMP_NS, "Rating", raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                xmp.read_metadata(packet)


class XmlMetadataTests(unittest.TestCase):
    def test_packet_round_trip(self):
        packet = xmp.loads()
        packet.set_property(xmp.XMP_NS, "CreatorTool", "sidecar-tools test")
        xmp.write_metadata(packet, Metadata(3, "Žlutá"))
        reparsed = xmp.loads(xmp.dumps(packet))
        self.assertEqual(xmp.read_metadata(reparsed), Metadata(3, "Žlutá"))
        self.assertEqual(reparsed.get_property(xmp.XMP_NS, "CreatorTool"), "sidecar-tools test")


if __name__ == "__main__":
    unittest.main()

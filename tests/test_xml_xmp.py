"""Exercise the production standard-library backend, without native dependencies."""
import sys
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from xml.parsers.expat import ExpatError

from sidecar_tools import dop, xmp
from sidecar_tools.mappings import get_profile
from sidecar_tools.metadata import Metadata
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_documents
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from sidecar_tools.__main__ import main
from sidecar_tools.transfer import transfer_files, TransferError
from test_transfer import iptc
from xmp_double import LANG
from test_transfer import DOP, HORSE

RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
DC = "http://purl.org/dc/elements/1.1/"


class PythonTransferTests(unittest.TestCase):
    def setUp(self):
        self.packet = xmp.loads(HORSE.read_text(encoding="utf-8"))

    def test_two_language_values_are_preserved(self):
        # Distinct default and translated values survive edits and serialization.
        dp, xp = get_profile("photolab-10.4"), get_profile("lightroom-6.14")
        self.packet.set_localized_text(DC, "title", "", "cs", "Překlad")
        before = xmp.dumps(self.packet)
        updated = transfer_documents(dop.load(DOP), self.packet, dp, xp).document
        packet = xmp.loads(xmp.dumps(updated))
        self.assertEqual(packet.get_localized_text(DC, "title", "", "cs"), "Překlad")
        self.assertEqual(packet.get_localized_text(DC, "title", "", "x-default"), "_TITLE_")
        self.assertEqual(xmp.dumps(self.packet), before)
        cleared = transfer_documents(dop_document(dp, "Horse.CR2"), packet, dp, xp, delete_missing=True).document
        restored = transfer_documents(dop.load(DOP), cleared, dp, xp).document
        self.assertEqual(restored.get_localized_text(DC, "title", "", "cs"), "Překlad")


    def test_fixture_round_trip_and_language_preservation(self):
        packet = self.packet
        dp, xp = get_profile("photolab-10.4"), get_profile("lightroom-6.14")
        document = dop.load(DOP)
        dc = "http://purl.org/dc/elements/1.1/"
        packet.set_localized_text(dc, "title", "", "cs", "Původní překlad")
        packet.set_localized_text(dc, "title", "", "de", "Übersetzung")
        before = packet.get_localized_text(dc, "title", "", "cs")
        original = xmp.dumps(packet)
        result = transfer_documents(document, packet, dp, xp)
        self.assertEqual(xmp.dumps(packet), original)
        old_tree, new_tree = ET.fromstring(original), ET.fromstring(xmp.dumps(result.document))
        for namespace, name in (
            ("http://ns.useplus.org/ldf/xmp/1.0/", "Licensor"),
            ("http://iptc.org/std/Iptc4xmpExt/2008-02-29/", "ArtworkOrObject"),
            ("http://ns.adobe.com/lightroom/1.0/", "hierarchicalSubject"),
        ):
            path = ".//{" + namespace + "}" + name
            old_node, new_node = old_tree.find(path), new_tree.find(path)
            self.assertIsNotNone(old_node, name)
            self.assertIsNotNone(new_node, name)
            self.assertEqual(ET.tostring(new_node), ET.tostring(old_node), name)
        self.assertEqual(result.document.get_localized_text(dc, "title", "", "cs"), before)
        self.assertTrue(result.document.does_property_exist("http://ns.useplus.org/ldf/xmp/1.0/", "Licensor"))
        reverse = transfer_documents(result.document, dop_document(dp, "Horse.CR2"), xp, dp)
        self.assertEqual(iptc(reverse.document), iptc(document))
        empty = transfer_documents(document, xmp.loads(), dp, xp)
        reparsed = xmp.loads(xmp.dumps(empty.document))
        self.assertEqual(iptc(transfer_documents(reparsed, dop_document(dp, "Horse.CR2"), xp, dp).document), iptc(document))

    def test_deletion_restoration_and_multivalue_rejection(self):
        dp, xp = get_profile("photolab-10.4"), get_profile("lightroom-6.14")
        dc = "http://purl.org/dc/elements/1.1/"
        self.packet.set_localized_text(dc, "title", "", "cs", "Translation")
        self.packet.set_localized_text(dc, "title", "", "de", "Übersetzung")
        cleared = transfer_documents(dop_document(dp, "Horse.CR2"), self.packet, dp, xp, delete_missing=True)
        root = ET.fromstring(xmp.dumps(cleared.document))
        title = root.find(".//{" + dc + "}title/{" + RDF + "}Alt")
        self.assertEqual([(li.get(LANG), li.text) for li in title], [("cs", "Translation"), ("de", "Übersetzung")])
        restored = transfer_documents(dop.load(DOP), cleared.document, dp, xp)
        self.assertEqual(restored.document.get_localized_text(dc, "title", "", "cs"), "Translation")
        self.assertEqual(restored.document.get_localized_text(dc, "title", "", "x-default"), "_TITLE_")
        self.assertTrue(restored.document.does_property_exist("http://ns.useplus.org/ldf/xmp/1.0/", "Licensor"))
        self.packet.append_array_item(dc, "creator", "Second creator")
        with self.assertRaises(TransferError):
            transfer_documents(self.packet, dop.load(DOP), xp, dp)

    def test_files_cli_overrides_creation_and_noop(self):
        dp, xp = get_profile("photolab-10.4"), get_profile("lightroom-6.14")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / "Photo.CR2.dop", root / "Photo.xmp"
            source.write_bytes(DOP.read_bytes())
            result = transfer_files(source, target, dp, xp, create_missing=True)
            self.assertTrue(result.written)
            before = target.read_bytes()
            self.assertFalse(transfer_files(source, target, dp, xp).written)
            self.assertEqual(target.read_bytes(), before)
            reverse = root / "Copy.CR2.dop"
            transfer_files(target, reverse, xp, dp, create_missing=True)
            self.assertEqual(iptc(dop.load(reverse)), iptc(dop.load(source)))
            target.write_bytes(HORSE.read_bytes())
            override = root / "override.json"
            override.write_text(json.dumps({"schema_version": 1, "profile": xp.id,
                "fields": {"iptc.title": {"enabled": False}}}), encoding="utf-8")
            with redirect_stdout(StringIO()):
                self.assertEqual(main(["transfer", "dop-to-xmp", str(source), str(target),
                    "--target-override", str(override)]), 0)
            packet = xmp.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(packet.get_localized_text("http://purl.org/dc/elements/1.1/", "title", "", "x-default"), "_LR_TITLE_")


class XmlPacketTests(unittest.TestCase):
    def test_create_and_edit_indexed_structures_with_nested_arrays(self):
        packet = xmp.loads()
        prefix = packet.register_namespace(xmp.IPTC_EXT, "Iptc4xmpExt")
        for city in ("Praha", "Brno"):
            index = packet.append_array_struct_item(xmp.IPTC_EXT, "LocationShown")
            packet.set_property(xmp.IPTC_EXT, f"LocationShown[{index}]/{prefix}City", city)
        path = f"LocationShown[2]/{prefix}TestNames"
        packet.append_array_item(xmp.IPTC_EXT, path, "First", {"prop_array_is_ordered": True})
        packet.append_array_item(xmp.IPTC_EXT, path, "Second")
        packet = xmp.loads(xmp.dumps(packet))
        self.assertEqual(packet.get_property(xmp.IPTC_EXT, f"LocationShown[1]/{prefix}City"), "Praha")
        self.assertEqual(packet.get_property(xmp.IPTC_EXT, f"{path}[2]"), "Second")
        packet.delete_property(xmp.IPTC_EXT, f"{path}[1]")
        self.assertEqual(packet.get_property(xmp.IPTC_EXT, f"{path}[1]"), "Second")
        before = xmp.dumps(packet)
        with self.assertRaises(IndexError):
            packet.set_property(xmp.IPTC_EXT, f"LocationShown[3]/{prefix}City", "Invalid")
        with self.assertRaises(ValueError):
            packet.set_property(xmp.IPTC_EXT, f"LocationShown[0]/{prefix}City", "Invalid")
        self.assertFalse(packet.does_property_exist(xmp.IPTC_EXT, "LocationShown[3]"))
        self.assertEqual(xmp.dumps(packet), before)

    def test_preserves_packet_comments_scoped_namespaces_and_qualified_unknowns(self):
        raw = f'''<?xpacket begin="" id="packet-id"?>
<!--before--><x:xmpmeta xmlns:x="adobe:ns:meta/" xmlns:rdf="{RDF}" xmlns:u="urn:original" xmlns:dc="{DC}">
<rdf:RDF><rdf:Description rdf:about="Photo.CR2"><!--inside-->
<dc:title><rdf:Alt><rdf:li xml:lang="x-default">Title</rdf:li><rdf:li xml:lang="cs">Překlad</rdf:li></rdf:Alt></dc:title>
<u:opaque xmlns:u="urn:scoped" u:type="u:Special" rdf:parseType="Resource"><rdf:value>Keep</rdf:value><u:qualifier>Original</u:qualifier></u:opaque>
</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>'''
        packet = xmp.loads(raw)
        result = transfer_documents(dop.load(DOP), packet, get_profile("photolab-10.4"), get_profile("lightroom-6.14"))
        serialized = xmp.dumps(result.document)
        for token in ('<?xpacket begin=', '<?xpacket end="w"?>', '<!--before-->', '<!--inside-->', 'xmlns:u="urn:scoped"', 'u:type="u:Special"', 'rdf:about="Photo.CR2"'):
            self.assertIn(token, serialized)
        original_node = ET.fromstring(raw).find('.//{urn:scoped}opaque')
        output_node = ET.fromstring(serialized).find('.//{urn:scoped}opaque')
        self.assertEqual(ET.tostring(original_node), ET.tostring(output_node))

    def test_import_and_generation_do_not_require_libxmp(self):
        with patch.dict(sys.modules, {"libxmp": None}):
            packet = xmp.loads()
            xmp.write_metadata(packet, Metadata(3, "Žlutá"))
            self.assertEqual(xmp.read_metadata(xmp.loads(xmp.dumps(packet))).color_label, "Žlutá")

    def test_rejects_doctype_invalid_roots_and_ambiguous_properties(self):
        for raw in ('<!DOCTYPE x [<!ENTITY e "value">]><x/>', '<unrelated/>', '  '):
            with self.subTest(raw=raw), self.assertRaises((ValueError, ExpatError)):
                xmp.loads(raw)
        packet = xmp.loads(f'<rdf:RDF xmlns:rdf="{RDF}" xmlns:dc="{DC}"><rdf:Description dc:title="first"><dc:title>second</dc:title></rdf:Description></rdf:RDF>')
        with self.assertRaises(ValueError):
            packet.set_property(DC, "title", "replacement")

    def test_scanner_metadata_to_dop(self):
        packet = xmp.loads(f'''<x:xmpmeta xmlns:x="adobe:ns:meta/" xmlns:rdf="{RDF}">
<rdf:RDF><rdf:Description rdf:about="Photo.CR2" xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" xmlns:dc="{DC}" xmlns:tiff="http://ns.adobe.com/tiff/1.0/" dc:Identifier="project/film" tiff:Orientation="6">
<photoshop:Source>negative film 35mm</photoshop:Source><photoshop:Instructions>device:scanner;preset:test</photoshop:Instructions>
</rdf:Description></rdf:RDF></x:xmpmeta>''')
        dp, xp = get_profile("photolab-10.4"), get_profile("lightroom-6.14")
        result = transfer_documents(packet, dop_document(dp, "Photo.CR2"), xp, dp)
        item = result.document['Sidecar']['Source']['Items'].sequence()[0]
        self.assertEqual(item['IPTC']['statusSource'], 'negative film 35mm')
        self.assertEqual(item['IPTC']['statusInstructions'], 'device:scanner;preset:test')
        self.assertEqual(item['Orientation'], 6)

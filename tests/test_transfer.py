from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from sidecar_tools import dop, xmp
from sidecar_tools.__main__ import main
from sidecar_tools.mappings import apply_override, get_profile
from sidecar_test_support import dop_document
from sidecar_tools.transfer import TransferError, transfer_documents, transfer_files, _atomic_write
from xmp_double import Packet, RDF, LANG

FIXTURES = Path(__file__).parent / "fixtures"
DOP = FIXTURES / "photolab/10.4/Test01.jpg.dop"
HORSE = FIXTURES / "lightroom/6/Horse.xmp"


def iptc(document):
    return document["Sidecar"]["Source"]["Items"].sequence()[0]["IPTC"]


class TransferTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("sidecar_tools.transfer.xmp.loads", side_effect=Packet)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dp, self.xp = get_profile("photolab-10.4"), get_profile("lightroom-6.14")
        self.document = dop.load(DOP)
        self.packet = Packet(HORSE.read_text(encoding="utf-8"))

    def test_all_iptc_fields_round_trip_preserves_other_xmp(self):
        original_dop = dop.dumps(self.document)
        original_xmp = self.packet.serialize_to_str()
        before = self.packet.node("Iptc4xmpExt:ArtworkOrObject")
        extension = ET.tostring(before)
        result = transfer_documents(self.document, self.packet, self.dp, self.xp)
        self.assertEqual(len(result.changes), 37)
        self.assertEqual(ET.tostring(result.document.node("Iptc4xmpExt:ArtworkOrObject")), extension)
        self.assertEqual(result.document.node("plus:Licensor").attrib, self.packet.node("plus:Licensor").attrib)
        self.assertEqual(result.document.node("lr:hierarchicalSubject")[0][0].text, "Dobronice")
        empty = dop_document(self.dp, "Horse.CR2")
        reverse = transfer_documents(result.document, empty, self.xp, self.dp)
        self.assertEqual(iptc(reverse.document), iptc(self.document))
        self.assertEqual(dop.dumps(self.document), original_dop)
        self.assertEqual(self.packet.serialize_to_str(), original_xmp)
        again = transfer_documents(self.document, result.document, self.dp, self.xp)
        self.assertEqual(again.changes, [])

    def test_missing_source_preserves_by_default_and_deletes_only_shared(self):
        empty = dop_document(self.dp, "Horse.CR2")
        result = transfer_documents(empty, self.packet, self.dp, self.xp)
        self.assertEqual(result.changes, [])
        result = transfer_documents(empty, self.packet, self.dp, self.xp, delete_missing=True)
        self.assertIsNone(result.document.node("dc:title"))
        self.assertIsNotNone(result.document.node("plus:Licensor"))
        self.assertIsNotNone(result.document.node("Iptc4xmpExt:LocationCreated"))
        self.assertIsNotNone(result.document.node("dc:subject"))
        reverse = transfer_documents(Packet(), self.document, self.xp, self.dp, delete_missing=True)
        self.assertEqual(iptc(reverse.document).entries, [])
        original_settings = self.document["Sidecar"]["Source"]["Items"].sequence()[0]["Settings"]
        self.assertEqual(reverse.document["Sidecar"]["Source"]["Items"].sequence()[0]["Settings"], original_settings)

    def test_languages_and_unknown_contact_members_survive(self):
        title = self.packet.node("dc:title")[0]
        ET.SubElement(title, RDF + "li", {LANG: "cs"}).text = "Původní překlad"
        ET.SubElement(title, RDF + "li", {LANG: "de"}).text = "Übersetzung"
        contact = self.packet.node("Iptc4xmpCore:CreatorContactInfo")
        contact.set("{urn:custom}Keep", "untouched")
        result = transfer_documents(self.document, self.packet, self.dp, self.xp)
        langs = {li.get(LANG): li.text for li in result.document.node("dc:title")[0]}
        self.assertEqual(langs, {"x-default": "_TITLE_", "cs": "Původní překlad", "de": "Übersetzung"})
        self.assertEqual(result.document.node("Iptc4xmpCore:CreatorContactInfo").get("{urn:custom}Keep"), "untouched")
        cleared = transfer_documents(dop_document(self.dp, "Horse.CR2"), result.document, self.dp, self.xp, delete_missing=True)
        self.assertEqual([li.get(LANG) for li in cleared.document.node("dc:title")[0]], ["cs", "de"])
        restored = transfer_documents(self.document, cleared.document, self.dp, self.xp)
        self.assertEqual({li.get(LANG): li.text for li in restored.document.node("dc:title")[0]}, langs)

    def test_missing_default_language_is_not_source_deletion(self):
        self.packet.node("dc:title")[0][0].set(LANG, "cs")
        with self.assertRaisesRegex(TransferError, "no x-default"):
            transfer_documents(self.packet, self.document, self.xp, self.dp, delete_missing=True)

    def test_empty_string_is_present(self):
        iptc(self.document)["statusTitle"] = ""
        result = transfer_documents(self.document, self.packet, self.dp, self.xp, delete_missing=True)
        self.assertEqual(result.document.node("dc:title")[0][0].text or "", "")
        reverse = transfer_documents(result.document, self.document, self.xp, self.dp)
        self.assertEqual(iptc(reverse.document)["statusTitle"], "")

    def test_multivalue_ambiguity_fails_without_mutating_inputs(self):
        ET.SubElement(self.packet.node("dc:creator")[0], RDF + "li").text = "Second creator"
        before = self.packet.serialize_to_str()
        for direction in (True, False):
            with self.subTest(direction=direction), self.assertRaises(TransferError):
                if direction:
                    transfer_documents(self.packet, self.document, self.xp, self.dp)
                else:
                    transfer_documents(self.document, self.packet, self.dp, self.xp)
        self.assertEqual(before, self.packet.serialize_to_str())
        removed = transfer_documents(dop_document(self.dp, "Horse.CR2"), self.packet, self.dp, self.xp, delete_missing=True)
        self.assertIsNone(removed.document.node("dc:creator"))

    def test_overrides_disable_and_redirect_both_endpoints(self):
        dp = apply_override(self.dp, {"schema_version": 1, "profile": self.dp.id, "fields": {
            "iptc.title": {"enabled": False}}})
        result = transfer_documents(self.document, self.packet, dp, self.xp, delete_missing=True)
        self.assertEqual(result.document.node("dc:title")[0][0].text, "_LR_TITLE_")
        prop = self.xp.field("iptc.title").properties[0].to_dict()
        prop.update(path=["custom:Title"], value_type="text")
        xp = apply_override(self.xp, {"schema_version": 1, "profile": self.xp.id,
            "namespaces": {"custom": "urn:custom"}, "fields": {"iptc.title": {"properties": [prop], "codec": "text"}}})
        source_prop = self.dp.field("iptc.title").properties[0].to_dict()
        source_prop["path"][-1] = "CustomTitle"
        dp = apply_override(self.dp, {"schema_version": 1, "profile": self.dp.id,
            "fields": {"iptc.title": {"properties": [source_prop]}}})
        iptc(self.document)["CustomTitle"] = "Redirected"
        result = transfer_documents(self.document, self.packet, dp, xp)
        parent, tag = result.document.parent("custom:Title")
        self.assertEqual(parent.get(tag), "Redirected")
        self.assertEqual(result.document.node("dc:title")[0][0].text, "_LR_TITLE_")
        back = transfer_documents(result.document, self.document, xp, dp)
        self.assertEqual(iptc(back.document)["CustomTitle"], "Redirected")

    def test_length_override_is_enforced_without_truncation(self):
        prop = self.xp.field("iptc.title").properties[0].to_dict()
        prop["constraints"] = {"max_length": 2, "length_unit": "utf8-bytes", "evidence": "user"}
        xp = apply_override(self.xp, {"schema_version": 1, "profile": self.xp.id,
            "fields": {"iptc.title": {"properties": [prop]}}})
        iptc(self.document)["statusTitle"] = "kůň"
        with self.assertRaisesRegex(TransferError, "max_length"):
            transfer_documents(self.document, self.packet, self.dp, xp)
        iptc(self.document)["statusTitle"] = "OK"
        result = transfer_documents(self.document, self.packet, self.dp, xp)
        self.assertEqual(result.document.node("dc:title")[0][0].text, "OK")

    def test_new_packet_and_dop_creation(self):
        result = transfer_documents(self.document, Packet(), self.dp, self.xp)
        self.assertEqual(result.document.node("dc:title")[0][0].text, "_TITLE_")
        document = dop_document(self.dp, "Horse.CR2")
        result = transfer_documents(self.packet, document, self.xp, self.dp)
        self.assertEqual(iptc(result.document)["statusTitle"], "_LR_TITLE_")
        self.assertEqual(dop.loads(dop.dumps(result.document)), result.document)

    def test_version_item_and_malformed_shape_checks(self):
        with self.assertRaises(TransferError):
            transfer_documents(self.document, self.packet, self.dp, self.xp, item_index=1)
        self.document["Sidecar"]["Software"] = "DxO PhotoLab 11.0"
        with self.assertRaises(TransferError):
            transfer_documents(self.document, self.packet, self.dp, self.xp)
        self.document["Sidecar"]["Software"] = "DxO PhotoLab 10.4"
        self.packet.node("dc:title")[0].tag = RDF + "Bag"
        with self.assertRaises(TransferError):
            transfer_documents(self.document, self.packet, self.dp, self.xp)

    def test_file_options_dry_run_atomic_failure_and_cli(self):
        with tempfile.TemporaryDirectory() as directory, patch("sidecar_tools.transfer.xmp.loads", side_effect=Packet):
            root = Path(directory)
            source, target = root / "Source.jpg.dop", root / "Target.xmp"
            source.write_bytes(DOP.read_bytes())
            with self.assertRaises(FileNotFoundError):
                transfer_files(source, target, self.dp, self.xp)
            result = transfer_files(source, target, self.dp, self.xp, create_missing=True, dry_run=True)
            self.assertTrue(result.created)
            self.assertFalse(target.exists())
            result = transfer_files(source, target, self.dp, self.xp, create_missing=True)
            self.assertTrue(result.written)
            before = target.read_bytes()
            result = transfer_files(source, target, self.dp, self.xp)
            self.assertFalse(result.written)
            self.assertEqual(target.read_bytes(), before)
            missing = root / "missing.dop"
            with self.assertRaises(FileNotFoundError):
                transfer_files(missing, target, self.dp, self.xp, create_missing=True, delete_missing=True)
            self.assertEqual(target.read_bytes(), before)
            target_dop = root / "Horse.CR2.dop"
            transfer_files(target, target_dop, self.xp, self.dp, create_missing=True)
            self.assertEqual(iptc(dop.load(target_dop)), iptc(self.document))
            stream = StringIO()
            with redirect_stdout(stream):
                self.assertEqual(main(["transfer", "dop-to-xmp", str(source), str(target), "--dry-run", "--format", "json"]), 0)
            self.assertFalse(json.loads(stream.getvalue())["written"])
            prop = self.xp.field("iptc.title").properties[0].to_dict()
            prop["constraints"] = {"max_length": 1, "length_unit": "characters", "evidence": "user"}
            xp = apply_override(self.xp, {"schema_version": 1, "profile": self.xp.id,
                "fields": {"iptc.title": {"properties": [prop]}}})
            with self.assertRaises(TransferError):
                transfer_files(source, target, self.dp, xp, delete_missing=True)
            self.assertEqual(target.read_bytes(), before)
            self.assertEqual(source.read_bytes(), DOP.read_bytes())


    def test_cardinality_counts_preserved_translations(self):
        ET.SubElement(self.packet.node("dc:title")[0], RDF + "li", {LANG: "cs"}).text = "Translation"
        ET.SubElement(self.packet.node("dc:title")[0], RDF + "li", {LANG: "de"}).text = "Übersetzung"
        prop = self.xp.field("iptc.title").properties[0].to_dict()
        prop["constraints"] = {"max_items": 1, "evidence": "user"}
        xp = apply_override(self.xp, {"schema_version": 1, "profile": self.xp.id,
            "fields": {"iptc.title": {"properties": [prop]}}})
        before = self.packet.serialize_to_str()
        with self.assertRaisesRegex(TransferError, "cardinality"):
            transfer_documents(self.document, self.packet, self.dp, xp)
        with self.assertRaisesRegex(TransferError, "cardinality"):
            transfer_documents(self.packet, self.document, xp, self.dp)
        self.assertEqual(self.packet.serialize_to_str(), before)

    def test_cli_override_and_empty_source_do_not_delete_data(self):
        with tempfile.TemporaryDirectory() as directory, patch("sidecar_tools.transfer.xmp.loads", side_effect=Packet):
            root = Path(directory)
            source, target, override = root / "Source.jpg.dop", root / "Target.xmp", root / "override.json"
            source.write_bytes(DOP.read_bytes())
            target.write_bytes(HORSE.read_bytes())
            override.write_text(json.dumps({"schema_version": 1, "profile": self.xp.id,
                "fields": {"iptc.title": {"enabled": False}}}), encoding="utf-8")
            with redirect_stdout(StringIO()):
                self.assertEqual(main(["transfer", "dop-to-xmp", str(source), str(target),
                    "--target-override", str(override)]), 0)
            self.assertEqual(Packet(target.read_text(encoding="utf-8")).node("dc:title")[0][0].text, "_LR_TITLE_")
            before = source.read_bytes()
            target.write_text(" ", encoding="utf-8")
            with self.assertRaisesRegex(TransferError, "empty file"):
                transfer_files(target, source, self.xp, self.dp, delete_missing=True)
            self.assertEqual(source.read_bytes(), before)

    def test_atomic_write_detects_changed_or_new_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "target.xmp"
            path.write_bytes(b"another writer")
            with self.assertRaises(TransferError):
                _atomic_write(path, b"replacement", b"old content")
            with self.assertRaises(OSError):
                _atomic_write(path, b"replacement", None)
            self.assertEqual(path.read_bytes(), b"another writer")
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_selected_virtual_copy_leaves_other_items_unchanged(self):
        items = self.document["Sidecar"]["Source"]["Items"]
        original = dop.loads(dop.dumps(self.document))
        second = dop.load(DOP)["Sidecar"]["Source"]["Items"].sequence()[0]
        items.entries.append(dop.Entry(None, second))
        result = transfer_documents(self.packet, self.document, self.xp, self.dp, item_index=1)
        updated = result.document["Sidecar"]["Source"]["Items"].sequence()
        self.assertEqual(updated[0], original["Sidecar"]["Source"]["Items"].sequence()[0])
        self.assertEqual(updated[1]["IPTC"]["statusTitle"], "_LR_TITLE_")

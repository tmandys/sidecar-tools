"""Preserve Lightcraft's private properties while transferring standard metadata."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from io import StringIO

from sidecar_tools import dop, xmp
from sidecar_tools.adapters import Lightroom6, PhotoLab10
from sidecar_tools.mappings import get_profile, apply_override
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_files, transfer_documents
from sidecar_tools.detection import resolve_profile
from sidecar_tools.properties import PropertyAccess, PropertyError, PropertyReadError, UnsupportedPropertyError
from sidecar_tools.__main__ import main

FIXTURES = Path(__file__).parent / 'fixtures'
LIGHTCRAFT = FIXTURES / 'lightcraft/0.14/Horse.xmp'
LC = 'http://ns.lightcraft.app/lc/1.0/'


def preserved_properties(packet):
    namespaces = (LC, xmp.CAMERA_RAW, xmp.EXIF, xmp.TIFF, xmp.XMP_MM,
                  'http://ns.useplus.org/ldf/xmp/1.0/',
                  'http://iptc.org/std/Iptc4xmpExt/2008-02-29/')
    def value(node):
        return node.tag, dict(node.attrib), node.text, [value(child) for child in node]
    root = ET.fromstring(xmp.dumps(packet))
    return [value(node) for description in root[0] for node in description
            if any(node.tag.startswith('{' + ns + '}') for ns in namespaces)
            or node.tag in {'{' + xmp.XMP_NS + '}CreateDate',
                            '{' + xmp.XMP_NS + '}ModifyDate'}]


class LightcraftXmpTests(unittest.TestCase):
    def test_detection_marker_priority_and_explicit_override(self):
        profile, selection = resolve_profile(LIGHTCRAFT)
        self.assertEqual(profile.id, 'lightcraft-0.14')
        self.assertEqual(selection['method'], 'xmp-lightcraft-settings')
        self.assertEqual(resolve_profile(LIGHTCRAFT, 'lightroom-6.14')[0].id, 'lightroom-6.14')
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'renamed.xmp'
            for body in ('other:settings="{}"', ''):
                path.write_text(f'<rdf:RDF xmlns:rdf="{xmp.RDF}" xmlns:other="{LC}">'
                                f'<rdf:Description {body}/></rdf:RDF>', encoding='utf-8')
                self.assertEqual(resolve_profile(path)[0].id,
                                 'lightcraft-0.14' if body else 'lightroom-6.14')

    def test_selection_api_validation_and_overrides(self):
        profile = get_profile('lightcraft-0.14')
        packet = xmp.load(LIGHTCRAFT)
        adapter = PropertyAccess(packet, profile)
        settings = packet.get_property(LC, 'settings')
        for state in ('pick', 'reject', 'none'):
            adapter.set_prop('photo.selection', state)
            self.assertEqual(adapter.get_prop('photo.selection'), state)
            self.assertEqual(packet.get_property(LC, 'flag'), state)
            before = xmp.dumps(packet)
            adapter.set_prop('photo.selection', state)
            self.assertEqual(xmp.dumps(packet), before)
        self.assertEqual(packet.get_property(LC, 'settings'), settings)
        self.assertEqual(adapter.get_prop('iptc.imageRating'), 3)
        for value in (None, True, 0, 'PICK', 'flagged', ''):
            before = xmp.dumps(packet)
            with self.assertRaises(PropertyError):
                adapter.set_prop('photo.selection', value)
            self.assertEqual(xmp.dumps(packet), before)
        packet.set_property(LC, 'flag', 'unknown')
        with self.assertRaises(PropertyReadError):
            adapter.get_prop('photo.selection', 'fallback')
        packet.delete_property(LC, 'flag')
        self.assertEqual(adapter.get_prop('photo.selection', 'missing'), 'missing')
        for field in ('development.bw', 'development.invert'):
            with self.assertRaises(UnsupportedPropertyError):
                adapter.set_prop(field, True)
        props = [p.to_dict() for p in profile.field('photo.selection').properties]
        props[0]['path'] = ['lc:customFlag']
        overridden = apply_override(profile, {'schema_version': 1, 'profile': profile.id,
            'fields': {'photo.selection': {'properties': props}}})
        custom = PropertyAccess(packet, overridden)
        custom.set_prop('photo.selection', 'reject')
        self.assertEqual(custom.get_prop('photo.selection'), 'reject')
        self.assertIsNone(adapter.get_prop('photo.selection'))

    def test_selection_transfers_and_missing_policy(self):
        lp, dp, xp = (get_profile(name) for name in
                      ('lightcraft-0.14', 'photolab-10.4', 'lightroom-6.14'))
        for state, code in [('pick', 0), ('reject', 1), ('none', 2)]:
            packet = xmp.load(LIGHTCRAFT)
            PropertyAccess(packet, lp).set_prop('photo.selection', state)
            result = transfer_documents(packet, dop_document(dp, 'Horse.CR2'), lp, dp,
                                        include='photo.selection')
            self.assertEqual(result.document['Sidecar']['Source']['Items'].sequence()[0]['ShouldProcess'], code)
            result = transfer_documents(result.document, xmp.load(LIGHTCRAFT), dp, lp,
                                        include='photo.selection')
            self.assertEqual(PropertyAccess(result.document, lp).get_prop('photo.selection'), state)
            self.assertEqual(PropertyAccess(result.document, lp).get_prop('iptc.imageRating'), 3)
            copied = transfer_documents(packet, xmp.load(LIGHTCRAFT), lp, lp, include='photo.selection')
            self.assertEqual(PropertyAccess(copied.document, lp).get_prop('photo.selection'), state)
        target = xmp.load(LIGHTCRAFT)
        missing = dop_document(dp, 'Horse.CR2')
        for delete, exclude, expected in [(False, (), 'none'), (True, (), None), (True, ('photo.*',), 'none')]:
            result = transfer_documents(missing, target, dp, lp, delete_missing=delete,
                                        include='photo.selection', exclude=exclude)
            self.assertEqual(PropertyAccess(result.document, lp).get_prop('photo.selection'), expected)
        # Lightroom has no flag binding: delete_missing must not erase lc:flag.
        result = transfer_documents(xmp.loads(), target, xp, lp, delete_missing=True,
                                    include='photo.selection')
        self.assertEqual(PropertyAccess(result.document, lp).get_prop('photo.selection'), 'none')

    def test_cli_get_set_and_transfer_auto_detection(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'Horse.xmp'
            path.write_bytes(LIGHTCRAFT.read_bytes())
            for state in ('pick', 'reject', 'none'):
                with redirect_stdout(StringIO()):
                    self.assertEqual(main(['set', str(path), '--set', f'photo.selection="{state}"']), 0)
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(main(['get', str(path), 'photo.selection', '--format', 'json']), 0)
                report = json.loads(output.getvalue())
                self.assertEqual(report['profile'], 'lightcraft-0.14')
                self.assertEqual(report['fields'][0]['value'], state)
            target = Path(directory) / 'Horse.CR2.dop'
            with redirect_stdout(StringIO()):
                self.assertEqual(main(['transfer', 'xmp-to-dop', str(path), str(target),
                                       '--create-missing', '--include', 'photo.selection']), 0)
            self.assertEqual(PhotoLab10(dop.load(target)).get_prop('photo.selection'), 'none')

    def test_mixed_xmp_glob_detects_each_profile(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'lc.xmp').write_bytes(LIGHTCRAFT.read_bytes())
            (root / 'lr.xmp').write_bytes((FIXTURES / 'lightroom/6/Horse.xmp').read_bytes())
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(['get', str(root / '*.xmp'), '--field', 'iptc.imageRating',
                                       '--format', 'json']), 0)
            self.assertEqual([row['profile'] for row in json.loads(output.getvalue())['files']],
                             ['lightcraft-0.14', 'lightroom-6.14'])
            destination = root / 'out'
            destination.mkdir()
            with redirect_stdout(StringIO()):
                self.assertEqual(main(['transfer', 'xmp-to-dop', str(root / '*.xmp'),
                                       '--target-dir', str(destination), '--image-extension', '.CR2',
                                       '--create-missing', '--include', 'photo.selection']), 0)
            self.assertEqual(PhotoLab10(dop.load(destination / 'lc.CR2.dop')).get_prop('photo.selection'), 'none')
            self.assertIsNone(PhotoLab10(dop.load(destination / 'lr.CR2.dop')).get_prop('photo.selection'))

    def test_import_and_delete_preserve_private_settings(self):
        original = LIGHTCRAFT.read_bytes()
        packet = xmp.load(LIGHTCRAFT)
        settings = packet.get_property(LC, 'settings')
        self.assertEqual(json.loads(settings)['version'], 1)
        self.assertEqual(json.loads(settings)['process'], 28)
        expected = preserved_properties(packet)
        source = FIXTURES / 'photolab/10.4/Test01.jpg.dop'
        with TemporaryDirectory() as directory:
            target = Path(directory) / 'Horse.xmp'
            target.write_bytes(original)
            result = transfer_files(source, target, include=['iptc.*', 'photo.colorLabel'])
            self.assertTrue(result.written)
            loaded = xmp.load(target)
            adapter = Lightroom6(loaded)
            source_adapter = PhotoLab10(dop.load(source))
            for field in ('iptc.title', 'iptc.creatorNames', 'iptc.imageRating', 'photo.colorLabel'):
                self.assertEqual(adapter.get_prop(field), source_adapter.get_prop(field))
            self.assertEqual(preserved_properties(loaded), expected)
            self.assertEqual(loaded.get_property(LC, 'settings'), settings)
            self.assertNotEqual(loaded.get_property(xmp.XMP_NS, 'MetadataDate'),
                                packet.get_property(xmp.XMP_NS, 'MetadataDate'))
            before = target.read_bytes()
            self.assertFalse(transfer_files(source, target, include=['iptc.*', 'photo.colorLabel']).written)
            self.assertEqual(target.read_bytes(), before)
            empty = Path(directory) / 'empty.dop'
            dop.dump(dop_document(get_profile('photolab-10.4'), 'Horse.CR2'), empty)
            self.assertTrue(transfer_files(empty, target, delete_missing=True,
                                          include=['iptc.*', 'photo.colorLabel']).written)
            loaded = xmp.load(target)
            self.assertIsNone(Lightroom6(loaded).get_prop('iptc.title'))
            self.assertEqual(preserved_properties(loaded), expected)
        self.assertEqual(LIGHTCRAFT.read_bytes(), original)

    def test_export_standard_metadata_to_dop(self):
        original = LIGHTCRAFT.read_bytes()
        with TemporaryDirectory() as directory:
            target = Path(directory) / 'Horse.CR2.dop'
            result = transfer_files(LIGHTCRAFT, target, create_missing=True,
                                    include=['iptc.*', 'photo.colorLabel'])
            self.assertTrue(result.written)
            adapter = PhotoLab10(dop.load(target))
            self.assertEqual(adapter.get_prop('iptc.imageRating'), 3)
            self.assertEqual(adapter.get_prop('photo.colorLabel'), 'Green')
            self.assertEqual(adapter.get_prop('iptc.title'), '_LR_TITLE_')
            # lc:flag is deliberately not treated as a Lightroom selection value.
            self.assertIsNone(adapter.get_prop('photo.selection'))
        self.assertEqual(LIGHTCRAFT.read_bytes(), original)

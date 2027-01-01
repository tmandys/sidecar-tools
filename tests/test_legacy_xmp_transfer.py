"""Transfer metadata without rewriting legacy Camera Raw development settings."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

from sidecar_tools import dop, xmp
from sidecar_tools.adapters import Lightroom6, PhotoLab10
from sidecar_tools.mappings import get_profile
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_files

FIXTURES = Path(__file__).parent / 'fixtures'
LEGACY = FIXTURES / 'camera-raw/3.1/Img_9152.xmp'


def tree_value(node):
    return (node.tag, dict(node.attrib), (node.text or '').strip(),
            [tree_value(child) for child in node])


def protected_content(packet):
    root = ET.fromstring(xmp.dumps(packet))
    namespaces = (xmp.CAMERA_RAW, xmp.EXIF, xmp.TIFF,
                  'http://ns.adobe.com/exif/1.0/aux/')
    return (dict(root.attrib), [tree_value(node) for description in root[0]
            for node in description if any(node.tag.startswith('{' + ns + '}')
                                           for ns in namespaces)])


class LegacyXmpTransferTests(unittest.TestCase):
    def test_import_metadata_and_delete_missing_preserve_settings(self):
        original_bytes = LEGACY.read_bytes()
        protected = protected_content(xmp.load(LEGACY))
        sources = [('dop', FIXTURES / 'photolab/10.4/Test01.jpg.dop', 'photolab-10.4'),
                   ('xmp', FIXTURES / 'lightroom/6/Horse.xmp', 'lightroom-6.14')]
        for kind, source, profile in sources:
            with self.subTest(source=kind), TemporaryDirectory() as directory:
                target = Path(directory) / 'Img_9152.xmp'
                target.write_bytes(original_bytes)
                source_bytes = source.read_bytes()
                result = transfer_files(source, target, profile, 'lightroom-6.14',
                                        include=['iptc.*', 'photo.colorLabel'])
                self.assertTrue(result.written)
                loaded = xmp.load(target)
                self.assertEqual(protected_content(loaded), protected)
                source_adapter = (PhotoLab10(dop.load(source)) if kind == 'dop'
                                  else Lightroom6(xmp.load(source)))
                for field in ('iptc.title', 'iptc.creatorNames', 'iptc.imageRating', 'photo.colorLabel'):
                    self.assertEqual(Lightroom6(loaded).get_prop(field), source_adapter.get_prop(field))
                self.assertTrue(loaded.does_property_exist(xmp.XMP_NS, 'MetadataDate'))
                for name in ('CreateDate', 'ModifyDate'):
                    self.assertFalse(loaded.does_property_exist(xmp.XMP_NS, name))
                # The second transfer is a no-op, including the metadata timestamp.
                before = target.read_bytes()
                again = transfer_files(source, target, profile, 'lightroom-6.14',
                                       include=['iptc.*', 'photo.colorLabel'])
                self.assertFalse(again.written)
                self.assertEqual(target.read_bytes(), before)
                empty = Path(directory) / 'empty.dop'
                dop.dump(dop_document(get_profile('photolab-10.4'), 'Img_9152.CR2'), empty)
                cleared = transfer_files(empty, target, 'photolab-10.4', 'lightroom-6.14',
                                         include=['iptc.*', 'photo.colorLabel'], delete_missing=True)
                self.assertTrue(cleared.written)
                loaded = xmp.load(target)
                self.assertIsNone(Lightroom6(loaded).get_prop('iptc.title'))
                self.assertEqual(protected_content(loaded), protected)
                self.assertEqual(source.read_bytes(), source_bytes)
        self.assertEqual(LEGACY.read_bytes(), original_bytes)

    def test_legacy_source_round_trip_preserves_crop_and_exif(self):
        original = LEGACY.read_bytes()
        with TemporaryDirectory() as directory:
            intermediate = Path(directory) / 'Img_9152.CR2.dop'
            transfer_files(LEGACY, intermediate, 'lightroom-6.14', 'photolab-10.4',
                           create_missing=True, include=['iptc.*', 'photo.colorLabel'])
            self.assertEqual(PhotoLab10(dop.load(intermediate)).get_prop('iptc.creatorNames'), 'unknown')
            target = Path(directory) / 'Img_9152.xmp'
            target.write_bytes(original)
            transfer_files(intermediate, target, 'photolab-10.4', 'lightroom-6.14',
                           include=['iptc.*', 'photo.colorLabel'])
            loaded = xmp.load(target)
            self.assertEqual(protected_content(loaded), protected_content(xmp.load(LEGACY)))
            self.assertEqual(loaded.get_property(xmp.XMP_NS, 'Rating'), '0')
            self.assertEqual(Lightroom6(loaded).get_prop('iptc.creatorNames'), 'unknown')
            self.assertEqual(LEGACY.read_bytes(), original)

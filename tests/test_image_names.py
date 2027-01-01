"""Image filename inference must be deterministic and never guess ambiguity."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sidecar_tools import dop, xmp
from sidecar_tools.transfer_batch import transfer_batch, plan_batch
from sidecar_tools.image_names import infer_image_name
from sidecar_tools.transfer import transfer_files, TransferError


class ImageNameTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def packet(self, name='Horse.xmp', raw=None, preserved=None):
        packet = xmp.loads()
        if raw is not None:
            packet.set_property(xmp.CAMERA_RAW, 'RawFileName', raw)
        if preserved is not None:
            packet.set_property(xmp.XMP_MM, 'PreservedFileName', preserved)
        path = self.root / name
        xmp.dump(packet, path)
        return path

    def test_real_lightroom_fixtures_attributes_and_elements(self):
        fixtures = Path(__file__).parent / 'fixtures'
        for source in [fixtures / 'lightcraft/0.14/Horse.xmp', fixtures / 'lightroom/6/Horse.xmp']:
            with self.subTest(source=source):
                result = transfer_files(source, self.root / 'Horse.dop', create_missing=True,
                                        exclude='*', dry_run=True)
                self.assertEqual(result.document['Sidecar']['Source']['Items'].sequence()[0]['Name'], 'Horse.CR2')
                self.assertEqual(result.profile_info['image_name_selection']['method'], 'xmp-metadata')
                self.assertFalse((self.root / 'Horse.dop').exists())

    def test_metadata_hints_and_explicit_precedence(self):
        source = self.packet(raw='Original.CR2', preserved='Other.NEF')
        with self.assertRaises(TransferError):
            infer_image_name(source)
        self.assertEqual(infer_image_name(source, image_name='Explicit.jpg')[0], 'Explicit.jpg')
        self.assertEqual(infer_image_name(source, target=self.root / 'Target.tif.dop')[0], 'Target.tif')
        for raw, preserved in [('Horse.CR2', None), (None, 'Horse.CR2'), ('Horse.CR2', 'horse.cr2')]:
            source = self.packet(raw=raw, preserved=preserved)
            name, evidence = infer_image_name(source)
            self.assertEqual(name, 'Horse.CR2')
            self.assertEqual(evidence['method'], 'xmp-metadata')

    def test_adjacent_image_missing_and_ambiguity(self):
        source = self.packet()
        (self.root / 'Unrelated.CR2').write_bytes(b'')
        with self.assertRaises(TransferError):
            infer_image_name(source)
        image = self.root / 'Horse.CR2'
        image.write_bytes(b'raw fixture placeholder')
        self.assertEqual(infer_image_name(source)[0], image.name)
        self.assertEqual(infer_image_name(source)[1]['method'], 'adjacent-image')
        (self.root / 'Horse.jpg').write_bytes(b'')
        target = self.root / 'Horse.dop'
        with self.assertRaises(TransferError):
            transfer_files(source, target, create_missing=True)
        self.assertFalse(target.exists())
        transfer_files(source, target, create_missing=True, image_name='Horse.CR2')
        self.assertEqual(dop.load(target)['Sidecar']['Source']['Items'].sequence()[0]['Name'], 'Horse.CR2')
        self.assertEqual(image.read_bytes(), b'raw fixture placeholder')

    def test_source_convention_and_unsafe_hints(self):
        source = self.packet(name='Horse.NEF.xmp')
        self.assertEqual(infer_image_name(source)[0], 'Horse.NEF')
        for unsafe in ['../Horse.CR2', 'C:\\Horse.CR2', '/Horse.CR2', 'Horse.txt', '']:
            source = self.packet(raw=unsafe)
            with self.assertRaises(TransferError):
                infer_image_name(source)
            # An explicit override bypasses unusable hints.
            self.assertEqual(infer_image_name(source, image_name='Horse.CR2')[0], 'Horse.CR2')

    def test_batch_infers_per_file_and_override_names_target(self):
        a = self.packet(name='A.xmp', raw='A.CR2')
        self.packet(name='B.xmp')
        (self.root / 'B.NEF').write_bytes(b'')
        output = self.root / 'out'
        report = transfer_batch([str(self.root / '*.xmp')], direction='xmp-to-dop',
                                target_dir=output, create_missing=True)
        self.assertEqual(report['written'], 2)
        for name in ['A.CR2', 'B.NEF']:
            self.assertEqual(dop.load(output / (name + '.dop'))['Sidecar']['Source']['Items'].sequence()[0]['Name'], name)
        pairs = plan_batch([a], 'xmp', target_dir=self.root / 'explicit', create_missing=True,
                           image_name='Override.tif')
        self.assertEqual(pairs[0].target.name, 'Override.tif.dop')

    def test_collision_preflight_and_existing_target_name_preserved(self):
        a = self.packet(name='A.xmp', raw='Same.CR2')
        self.packet(name='B.xmp', raw='Same.CR2')
        output = self.root / 'out'
        with self.assertRaises(TransferError):
            transfer_batch([str(self.root / '*.xmp')], direction='xmp-to-dop',
                           target_dir=output, create_missing=True)
        self.assertFalse(output.exists())
        target = self.root / 'Existing.CR2.dop'
        transfer_files(a, target, create_missing=True)
        # image_name is for creation, not renaming an existing DOP item.
        transfer_files(a, target, image_name='Ignored.NEF')
        self.assertEqual(dop.load(target)['Sidecar']['Source']['Items'].sequence()[0]['Name'], 'Existing.CR2')

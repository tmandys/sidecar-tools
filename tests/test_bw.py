"""Explicit desaturation, independent of negative/positive scan inversion."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sidecar_tools import dop, xmp
from sidecar_tools.adapters import Lightroom6, PhotoLab10, UnsupportedVersionError
from sidecar_tools.__main__ import main
from sidecar_tools.mappings import get_profile
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_files, TransferError
from test_lightroom_xmp_creation import metadata


FIXTURES = Path(__file__).parent / 'fixtures'


class BwTests(unittest.TestCase):
    def test_inversion_and_bw_recreate_minimal_bw_recipe(self):
        expected = xmp.load(FIXTURES / 'xmp-recipes/negative-bw.xmp')
        for bw_first in (True, False):
            with self.subTest(bw_first=bw_first):
                packet = xmp.loads()
                adapter = Lightroom6(packet)
                if bw_first:
                    adapter.write_bw(True)
                adapter.write_invert(True)
                adapter.write_bw(True)
                expected.set_property(xmp.XMP_NS, 'MetadataDate', packet.get_property(xmp.XMP_NS, 'MetadataDate'))
                self.assertEqual(metadata(xmp.dumps(packet)), metadata(xmp.dumps(expected)))
                before = xmp.dumps(packet)
                adapter.write_bw(True)
                self.assertEqual(xmp.dumps(packet), before)

    def test_only_saturation_changes_and_false_resets_to_zero(self):
        packet = xmp.load(FIXTURES / 'xmp-recipes/negative.xmp')
        packet.set_property(xmp.DC, 'format', 'image/tiff')
        packet.set_property(xmp.CAMERA_RAW, 'Saturation', '37')
        expected = xmp.loads(xmp.dumps(packet))
        for bw, saturation in ((True, '-100'), (False, '0')):
            Lightroom6(packet).write_bw(bw)
            expected.set_property(xmp.CAMERA_RAW, 'Saturation', saturation)
            expected.set_property(xmp.XMP_NS, 'MetadataDate', packet.get_property(xmp.XMP_NS, 'MetadataDate'))
            self.assertEqual(metadata(xmp.dumps(packet)), metadata(xmp.dumps(expected)))
        blank = xmp.loads()
        Lightroom6(blank).write_bw(True)
        self.assertFalse(blank.does_property_exist(xmp.CAMERA_RAW, 'ToneCurvePV2012'))

    def test_invalid_options_and_version_preserve_packet(self):
        packet = xmp.loads()
        before = xmp.dumps(packet)
        for invalid in (None, 1, 'true'):
            with self.assertRaises(ValueError):
                Lightroom6(packet).write_bw(invalid)
            self.assertEqual(xmp.dumps(packet), before)
        packet.set_property(xmp.CAMERA_RAW, 'ProcessVersion', 'unknown')
        before = xmp.dumps(packet)
        with self.assertRaises(UnsupportedVersionError):
            Lightroom6(packet).write_bw(True)
        self.assertEqual(xmp.dumps(packet), before)

    def test_batch_dry_run_creation_preservation_reset_and_noop(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'Scan.jpg.dop'
            source.write_bytes((FIXTURES / 'photolab/10.4/TestBW_pos.jpg.dop').read_bytes())
            target = source.with_name('Scan.xmp')
            command = ['transfer', 'dop-to-xmp', str(Path(directory) / '*.dop'), '--create-missing']
            with redirect_stdout(StringIO()):
                self.assertEqual(main(command + ['--invert', '--bw', '--dry-run']), 0)
                self.assertFalse(target.exists())
                self.assertEqual(main(command + ['--invert', '--bw']), 0)
            packet = xmp.load(target)
            self.assertEqual(packet.get_property(xmp.CAMERA_RAW, 'Saturation'), '-100')
            dp, xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')
            before = target.read_bytes()
            result = transfer_files(source, target, dp, xp, bw=True, invert=True)
            self.assertFalse(result.written)
            self.assertEqual(target.read_bytes(), before)
            transfer_files(source, target, dp, xp, invert=True)  # Unreadable source BW preserves saturation.
            self.assertEqual(target.read_bytes(), before)
            with redirect_stdout(StringIO()):
                self.assertEqual(main(['transfer', 'dop-to-xmp', str(source), str(target), '--no-bw', '--invert']), 0)
            packet = xmp.load(target)
            self.assertEqual(packet.get_property(xmp.CAMERA_RAW, 'Saturation'), '0')
            self.assertEqual(packet.get_property(xmp.CAMERA_RAW, 'ToneCurvePV2012[1]'), '0, 255')
            original_dop = source.read_bytes()
            with self.assertRaises(TransferError):
                transfer_files(target, source, xp, dp, bw='yes')
            self.assertEqual(source.read_bytes(), original_dop)


def dop_item(document, index=0):
    return document['Sidecar']['Source']['Items'].sequence()[index]


class DopBwTests(unittest.TestCase):
    def test_creation_matches_user_supplied_overrides(self):
        # Exact recipe supplied by the user from PhotoLab, not inferred from XMP.
        reference = dop.loads('''Overrides = {
ColorGradingActive = true,
HSLMaster = { Hue = 0, Saturation = -100, },
HSLActive = true,
}''')['Overrides']
        document = dop_document(get_profile('photolab-10.4'), 'Scan.tif', bw=True)
        restored = dop.loads(dop.dumps(document))
        self.assertEqual(dop_item(restored)['Settings']['Overrides'], reference)
        self.assertEqual(dop_item(restored)['Settings']['Version'], '21.3')

    def test_preserves_other_members_settings_and_virtual_copies(self):
        document = dop.load(FIXTURES / 'photolab/10.4/TestBW_inverted.jpg.dop')
        items = document['Sidecar']['Source']['Items']
        items.entries.append(dop.Entry(None, deepcopy(dop_item(document))))
        overrides = dop_item(document, 1)['Settings']['Overrides']
        overrides['HSLMaster'] = dop.loads('HSLMaster = { Hue = 12, Saturation = 30, Luminance = 17, }')['HSLMaster']
        expected = deepcopy(document)
        for bw in (True, False):
            PhotoLab10(document).write_bw(bw, item_index=1)
            expected_overrides = dop_item(expected, 1)['Settings']['Overrides']
            expected_overrides['HSLMaster']['Hue'] = 0
            expected_overrides['HSLMaster']['Saturation'] = -100 if bw else 0
            expected_overrides['ColorGradingActive'] = True
            expected_overrides['HSLActive'] = True
            dop_item(expected, 1)['ModificationDate'] = dop_item(document, 1)['ModificationDate']
            expected['Sidecar']['Date'] = document['Sidecar']['Date']
            self.assertEqual(dop.loads(dop.dumps(document)), expected)
            before = dop.dumps(document)
            PhotoLab10(document).write_bw(bw, item_index=1)
            self.assertEqual(dop.dumps(document), before)

    def test_validation_does_not_partially_update_document(self):
        document = dop_document(get_profile('photolab-10.4'), 'Scan.tif', invert=True)
        adapter = PhotoLab10(document)
        before = dop.dumps(document)
        for invalid in (None, 1, 'true'):
            with self.assertRaises(ValueError):
                adapter.write_bw(invalid, item_index=0)
            self.assertEqual(dop.dumps(document), before)
        with self.assertRaises(IndexError):
            adapter.write_bw(True, item_index=1)
        self.assertEqual(dop.dumps(document), before)
        settings = dop_item(document)['Settings']
        settings['Version'] = '99.0'
        before = dop.dumps(document)
        with self.assertRaises(UnsupportedVersionError):
            adapter.write_bw(True, item_index=0)
        self.assertEqual(dop.dumps(document), before)
        settings['Version'] = '21.3'
        settings['Overrides']['HSLMaster'] = dop.loads('M = { Hue = 0, Saturation = 1, Saturation = 2, }')['M']
        before = dop.dumps(document)
        with self.assertRaises(ValueError):
            adapter.write_bw(True, item_index=0)
        self.assertEqual(dop.dumps(document), before)

    def test_cli_batch_creation_reset_preservation_and_noop(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'Scan.xmp'
            target = Path(directory) / 'Scan.tif.dop'
            xmp.dump(xmp.loads(), source)
            command = ['transfer', 'xmp-to-dop', str(Path(directory) / '*.xmp'),
                       '--image-extension', '.tif', '--create-missing']
            with redirect_stdout(StringIO()):
                self.assertEqual(main(command + ['--invert', '--bw', '--dry-run']), 0)
                self.assertFalse(target.exists())
                self.assertEqual(main(command + ['--invert', '--bw']), 0)
            overrides = dop_item(dop.load(target))['Settings']['Overrides']
            self.assertEqual(overrides['HSLMaster']['Saturation'], -100)
            self.assertEqual(overrides['ToneCurveMasterPoints'].sequence(), [0, 1, 1, 0])
            dp, xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')
            before = target.read_bytes()
            for options in ({'bw': True}, {}):
                result = transfer_files(source, target, xp, dp, **options)
                self.assertFalse(result.written)
                self.assertEqual(target.read_bytes(), before)
            with redirect_stdout(StringIO()):
                self.assertEqual(main(['transfer', 'xmp-to-dop', str(source), str(target), '--no-bw']), 0)
            overrides = dop_item(dop.load(target))['Settings']['Overrides']
            self.assertEqual(overrides['HSLMaster']['Saturation'], 0)
            self.assertEqual(overrides['ToneCurveMasterPoints'].sequence(), [0, 1, 1, 0])


if __name__ == '__main__':
    unittest.main()

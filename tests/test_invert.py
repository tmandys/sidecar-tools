"""Linear scan inversion is an explicit application development operation."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

from sidecar_tools import dop, xmp
from sidecar_tools.adapters import PhotoLab10, Lightroom6, UnsupportedVersionError
from sidecar_tools.__main__ import main
from sidecar_tools.mappings import get_profile
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_files, TransferError


FIXTURES = Path(__file__).parent / "fixtures" / "photolab" / "10.4"


def item(document):
    return document['Sidecar']['Source']['Items'].sequence()[0]


class InvertTests(unittest.TestCase):
    def test_existing_fixtures_preserve_every_other_setting(self):
        for filename in ('TestBW_pos.jpg.dop', 'TestBW_inverted.jpg.dop'):
            for invert in (True, False):
                with self.subTest(filename=filename, invert=invert):
                    document = dop.load(FIXTURES / filename)
                    expected = deepcopy(document)
                    settings = item(document)['Settings']
                    original = settings['Overrides']
                    if 'inverted' in filename:
                        # The fixture uses an inverted curve with adjusted endpoints.
                        self.assertEqual(original['ToneCurveMasterPoints'].sequence()[1::2], [1, 0])
                        self.assertTrue(original['ToneCurveActive'])
                    PhotoLab10(document).write_invert(invert, item_index=0)
                    updated = item(dop.loads(dop.dumps(document)))['Settings']['Overrides']
                    self.assertEqual(updated['ToneCurveMasterPoints'].sequence(),
                                     [0, 1, 1, 0] if invert else [0, 0, 1, 1])
                    self.assertEqual(updated['ToneCurveMasterGamma'], 1)
                    self.assertIs(updated['ToneCurveActive'], True)
                    expected_overrides = item(expected)['Settings']['Overrides']
                    for key in ('ToneCurveMasterPoints', 'ToneCurveMasterGamma', 'ToneCurveActive'):
                        expected_overrides[key] = updated[key]
                    item(expected)['ModificationDate'] = item(document)['ModificationDate']
                    expected['Sidecar']['Date'] = document['Sidecar']['Date']
                    self.assertEqual(document, expected)
                    serialized = dop.dumps(document)
                    PhotoLab10(document).write_invert(invert, item_index=0)
                    self.assertEqual(dop.dumps(document), serialized)

    def test_create_and_reset_without_xmp_or_native_libraries(self):
        profile = get_profile('photolab-10.4')
        plain = dop_document(profile, 'Scan.tif')
        settings = item(dop.loads(dop.dumps(plain)))['Settings']
        self.assertEqual(settings['Version'], '21.3')
        self.assertEqual([entry.key for entry in settings.entries], ['Version'])
        self.assertIsNone(PhotoLab10(plain).read_invert())
        self.assertIsNone(PhotoLab10(plain).read_bw())
        document = dop_document(profile, 'Scan.tif', invert=True)
        self.assertEqual(item(document)['Settings']['Version'], '21.3')
        PhotoLab10(document).write_invert(False, item_index=0)
        reloaded = dop.loads(dop.dumps(document))
        self.assertEqual(item(reloaded)['Settings']['Overrides']['ToneCurveMasterPoints'].sequence(), [0, 0, 1, 1])

    def test_invalid_requests_leave_document_unchanged(self):
        document = dop.load(FIXTURES / 'TestBW_pos.jpg.dop')
        adapter = PhotoLab10(document)
        before = dop.dumps(document)
        for value in (1, 'true', None):
            with self.assertRaises(ValueError):
                adapter.write_invert(value, item_index=0)
        with self.assertRaises(IndexError):
            adapter.write_invert(True, item_index=1)
        self.assertEqual(dop.dumps(document), before)
        item(document)['Settings']['Version'] = '99.0'
        before = dop.dumps(document)
        with self.assertRaises(UnsupportedVersionError):
            adapter.write_invert(True, item_index=0)
        self.assertEqual(dop.dumps(document), before)

    def test_cli_creation_dry_run_reset_and_noop(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'Scan.xmp'
            target = Path(directory) / 'Scan.tif.dop'
            xmp.dump(xmp.loads(), source)
            command = ['transfer', 'xmp-to-dop', str(source), str(target), '--create-missing']
            with redirect_stdout(StringIO()):
                self.assertEqual(main(command + ['--invert', '--dry-run']), 0)
                self.assertFalse(target.exists())
                self.assertEqual(main(command + ['--invert']), 0)
            self.assertEqual(item(dop.load(target))['Settings']['Overrides']['ToneCurveMasterPoints'].sequence(), [0, 1, 1, 0])
            before = target.read_bytes()
            dp, xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')
            result = transfer_files(source, target, xp, dp, invert=True)
            self.assertFalse(result.written)
            self.assertEqual(target.read_bytes(), before)
            with redirect_stdout(StringIO()):
                self.assertEqual(main(command + ['--no-invert']), 0)
            self.assertEqual(item(dop.load(target))['Settings']['Overrides']['ToneCurveMasterPoints'].sequence(), [0, 0, 1, 1])
            with self.assertRaises(TransferError):
                transfer_files(target, source, dp, xp, invert='yes')


def curves(packet):
    root = ET.fromstring(xmp.dumps(packet))
    return {name: [node.text for node in root.findall(
        './{%s}RDF/{%s}Description/{%s}%s/{%s}Seq/{%s}li' %
        (xmp.RDF, xmp.RDF, xmp.CAMERA_RAW, name, xmp.RDF, xmp.RDF)
    )] for name in ('ToneCurvePV2012', 'ToneCurvePV2012Red', 'ToneCurvePV2012Green', 'ToneCurvePV2012Blue')}


class XmpInvertTests(unittest.TestCase):
    def test_create_matches_minimal_negative_recipe_metadata(self):
        from test_lightroom_xmp_creation import metadata
        fixture = FIXTURES.parents[1] / 'xmp-recipes' / 'negative.xmp'
        expected = xmp.load(fixture)
        packet = xmp.loads()
        Lightroom6(packet).write_invert(True)
        expected.set_property(xmp.XMP_NS, 'MetadataDate', packet.get_property(xmp.XMP_NS, 'MetadataDate'))
        self.assertEqual(metadata(xmp.dumps(packet)), metadata(xmp.dumps(expected)))
        before = xmp.dumps(packet)
        Lightroom6(packet).write_invert(True)
        self.assertEqual(xmp.dumps(packet), before)

    def test_bw_saturation_rgb_curves_and_unrelated_metadata_preserved(self):
        fixture = FIXTURES.parents[1] / 'xmp-recipes' / 'negative-bw.xmp'
        packet = xmp.load(fixture)
        packet.set_property(xmp.DC, 'format', 'image/tiff')
        packet.set_array_item(xmp.CAMERA_RAW, 'ToneCurvePV2012Red', 1, '0, 17')
        rgb_before = curves(packet)
        for invert in (False, True):
            Lightroom6(packet).write_invert(invert)
            packet = xmp.loads(xmp.dumps(packet))
            self.assertEqual(packet.get_property(xmp.CAMERA_RAW, 'Saturation'), '-100')
            self.assertEqual(packet.get_property(xmp.DC, 'format'), 'image/tiff')
            for name in ('ToneCurvePV2012Red', 'ToneCurvePV2012Green', 'ToneCurvePV2012Blue'):
                self.assertEqual(curves(packet)[name], rgb_before[name])
            self.assertEqual(curves(packet)['ToneCurvePV2012'],
                             ['0, 255', '255, 0'] if invert else ['0, 0', '255, 255'])

    def test_invalid_requests_preserve_packet(self):
        packet = xmp.loads()
        before = xmp.dumps(packet)
        with self.assertRaises(ValueError):
            Lightroom6(packet).write_invert(1)
        self.assertEqual(xmp.dumps(packet), before)
        packet.set_property(xmp.CAMERA_RAW, 'ProcessVersion', 'unknown')
        before = xmp.dumps(packet)
        with self.assertRaises(UnsupportedVersionError):
            Lightroom6(packet).write_invert(True)
        self.assertEqual(xmp.dumps(packet), before)

    def test_cli_xmp_creation_reset_dry_run_and_noop(self):
        with TemporaryDirectory() as directory:
            source = FIXTURES / 'TestBW_pos.jpg.dop'
            target = Path(directory) / 'Scan.xmp'
            command = ['transfer', 'dop-to-xmp', str(source), str(target), '--create-missing']
            with redirect_stdout(StringIO()):
                self.assertEqual(main(command + ['--invert', '--dry-run']), 0)
                self.assertFalse(target.exists())
                self.assertEqual(main(command + ['--invert']), 0)
            self.assertEqual(curves(xmp.load(target))['ToneCurvePV2012'], ['0, 255', '255, 0'])
            dp, xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')
            before = target.read_bytes()
            result = transfer_files(source, target, dp, xp, invert=True)
            self.assertFalse(result.written)
            self.assertEqual(target.read_bytes(), before)
            with redirect_stdout(StringIO()):
                self.assertEqual(main(command + ['--no-invert']), 0)
            self.assertEqual(curves(xmp.load(target))['ToneCurvePV2012'], ['0, 0', '255, 255'])


if __name__ == '__main__':
    unittest.main()

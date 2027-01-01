"""Conservative decoding of known scan recipes; never guess missing booleans."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sidecar_tools import dop, xmp
from sidecar_tools.adapters import PhotoLab10, Lightroom6, ID_BW, ID_INVERT
from sidecar_tools.properties import PropertyReadError, set_properties, set_file
from sidecar_tools.mappings import get_profile, apply_override
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_documents, transfer_files


FIXTURES = Path(__file__).parent / 'fixtures'


def item(document):
    return document['Sidecar']['Source']['Items'].sequence()[0]


class RecipeReadingTests(unittest.TestCase):
    def setUp(self):
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')

    def test_roundtrip_true_false_missing_and_no_mutation(self):
        for adapter, serialize in ((PhotoLab10(dop_document(self.dp, 'Scan.tif')), dop.dumps),
                                   (Lightroom6(xmp.loads()), xmp.dumps)):
            for key in (ID_BW, ID_INVERT):
                sentinel = object()
                self.assertIs(adapter.get_prop(key, sentinel), sentinel)
                for value in (True, False):
                    adapter.set_prop(key, value)
                    before = serialize(adapter.document)
                    self.assertIs(adapter.get_prop(key, sentinel), value)
                    self.assertEqual(serialize(adapter.document), before)

    def test_minimal_recipes_and_dop_base_overrides(self):
        for name in ('negative.xmp', 'negative-bw.xmp'):
            adapter = Lightroom6(xmp.load(FIXTURES / 'xmp-recipes' / name))
            self.assertIs(adapter.get_prop(ID_INVERT), True)
            self.assertIs(adapter.get_prop(ID_BW), True if name == 'negative-bw.xmp' else None)
        for name, inverted in (('TestBW_pos.jpg.dop', False), ('TestBW_inverted.jpg.dop', True)):
            adapter = PhotoLab10(dop.load(FIXTURES / 'photolab/10.4' / name))
            self.assertIs(adapter.get_prop(ID_INVERT), inverted)
            # HSLActive=true and ColorGradingActive=false is not our BW recipe.
            with self.assertRaises(PropertyReadError):
                adapter.get_prop(ID_BW, False)
        document = dop_document(self.dp, 'Scan.tif', invert=True, bw=True)
        settings = item(document)['Settings']
        settings['Base'] = settings['Overrides']
        settings['Overrides'] = dop.Table()
        self.assertTrue(PhotoLab10(document).get_prop(ID_INVERT))
        self.assertTrue(PhotoLab10(document).get_prop(ID_BW))
        settings['Overrides']['ToneCurveActive'] = False
        settings['Overrides']['HSLActive'] = False
        self.assertIs(PhotoLab10(document).get_prop(ID_INVERT), False)
        self.assertIs(PhotoLab10(document).get_prop(ID_BW), False)

    def test_dop_rejects_custom_partial_duplicate_and_wrong_typed_settings(self):
        cases = [
            (ID_INVERT, 'ToneCurveMasterPoints = {0, 1, 0.5, 0.4, 1, 0}'),
            (ID_INVERT, 'ToneCurveMasterGamma = 2'),
            (ID_INVERT, 'ToneCurveMasterGamma = true'),
            (ID_INVERT, 'ToneCurveActive = 1'),
            (ID_BW, 'HSLMaster = {Hue = 0, Saturation = -70}'),
            (ID_BW, 'HSLMaster = {Hue = 1, Saturation = -100}'),
            (ID_BW, 'HSLMaster = {Hue = 0}'),
            (ID_BW, 'HSLMaster = {Hue = 0, Saturation = true}'),
            (ID_BW, 'ColorGradingActive = false'),
        ]
        for key, patch in cases:
            with self.subTest(patch=patch):
                document = dop_document(self.dp, 'Scan.tif', invert=True, bw=True)
                overrides = item(document)['Settings']['Overrides']
                for entry in dop.loads(patch).root.entries:
                    overrides[entry.key] = entry.value
                before = dop.dumps(document)
                with self.assertRaises(PropertyReadError):
                    PhotoLab10(document).get_prop(key, False)
                self.assertEqual(dop.dumps(document), before)
        for key, missing in ((ID_INVERT, 'ToneCurveMasterGamma'), (ID_BW, 'ColorGradingActive')):
            document = dop_document(self.dp, 'Scan.tif', invert=True, bw=True)
            overrides = item(document)['Settings']['Overrides']
            overrides.entries[:] = [e for e in overrides.entries if e.key != missing]
            with self.assertRaises(PropertyReadError):
                PhotoLab10(document).get_prop(key)
        document = dop_document(self.dp, 'Scan.tif', bw=True)
        item(document)['Settings']['Overrides'].entries.append(dop.Entry('HSLActive', False))
        with self.assertRaises(PropertyReadError):
            PhotoLab10(document).get_prop(ID_BW)

    def test_xmp_custom_curves_types_versions_and_numeric_equivalence(self):
        packet = xmp.loads()
        adapter = Lightroom6(packet)
        adapter.set_prop(ID_INVERT, True)
        packet.set_array_item(xmp.CAMERA_RAW, 'ToneCurvePV2012', 1, '0.0, 255.00')
        self.assertTrue(adapter.get_prop(ID_INVERT))
        for bad in ('0, 240', '0, NaN', 'invalid', '0, 255, 0'):
            packet.set_array_item(xmp.CAMERA_RAW, 'ToneCurvePV2012', 1, bad)
            with self.assertRaises(PropertyReadError):
                adapter.get_prop(ID_INVERT, False)
        adapter.set_prop(ID_INVERT, True)
        packet.append_array_item(xmp.CAMERA_RAW, 'ToneCurvePV2012', '128, 128')
        with self.assertRaises(PropertyReadError):
            adapter.get_prop(ID_INVERT)
        adapter.set_prop(ID_INVERT, True)
        packet.set_property(xmp.CAMERA_RAW, 'ToneCurveName', 'Linear')
        with self.assertRaises(PropertyReadError):
            adapter.get_prop(ID_INVERT)
        for text, expected in (('-100.0', True), ('0.0', False)):
            packet.set_property(xmp.CAMERA_RAW, 'Saturation', text)
            self.assertIs(adapter.get_prop(ID_BW), expected)
        for text in ('-99', 'NaN', 'Infinity', 'true'):
            packet.set_property(xmp.CAMERA_RAW, 'Saturation', text)
            with self.assertRaises(PropertyReadError):
                adapter.get_prop(ID_BW, False)
        adapter.set_prop(ID_BW, True)
        packet.set_property(xmp.CAMERA_RAW, 'ProcessVersion', 'unknown')
        with self.assertRaises(PropertyReadError):
            adapter.get_prop(ID_BW)
        packet = xmp.loads(f'<rdf:RDF xmlns:rdf="{xmp.RDF}" xmlns:crs="{xmp.CAMERA_RAW}">'
                           '<rdf:Description crs:Saturation="-100"><crs:Saturation>0</crs:Saturation>'
                           '</rdf:Description></rdf:RDF>')
        with self.assertRaises(PropertyReadError):
            Lightroom6(packet).get_prop(ID_BW)

    def test_known_values_transfer_both_directions_and_virtual_copies(self):
        for invert in (True, False):
            for bw in (True, False):
                document = dop_document(self.dp, 'Scan.tif', invert=invert, bw=bw)
                result = transfer_documents(document, xmp.loads(), self.dp, self.xp)
                self.assertIs(Lightroom6(result.document).get_prop(ID_INVERT), invert)
                self.assertIs(Lightroom6(result.document).get_prop(ID_BW), bw)
                restored = transfer_documents(result.document, dop_document(self.dp, 'Scan.tif'), self.xp, self.dp)
                self.assertIs(PhotoLab10(restored.document).get_prop(ID_INVERT), invert)
                self.assertIs(PhotoLab10(restored.document).get_prop(ID_BW), bw)
        items = document['Sidecar']['Source']['Items']
        items.entries.append(dop.Entry(None, deepcopy(items.sequence()[0])))
        adapter = PhotoLab10(document)
        adapter.set_prop(ID_BW, True, item_index=1)
        self.assertIs(adapter.get_prop(ID_BW, item_index=1), True)
        self.assertIs(adapter.get_prop(ID_BW), False)

    def test_unknown_transfer_preserves_target_even_with_delete_and_explicit_set_repairs(self):
        packet = xmp.loads()
        packet.set_property(xmp.CAMERA_RAW, 'Saturation', '-50')
        target = dop_document(self.dp, 'Scan.tif', bw=True, invert=True)
        result = transfer_documents(packet, target, self.xp, self.dp, delete_missing=True)
        self.assertIs(PhotoLab10(result.document).get_prop(ID_BW), True)
        self.assertIs(PhotoLab10(result.document).get_prop(ID_INVERT), True)
        self.assertTrue(result.warnings)
        self.assertIn({'field_id': ID_BW, 'reason': 'unreadable-source-recipe'}, result.skipped)
        edited = set_properties(packet, self.xp, {ID_BW: True})
        self.assertIs(Lightroom6(edited.document).get_prop(ID_BW), True)
        self.assertFalse(edited.changes[0]['before_readable'])

    def test_file_roundtrip_and_overrides(self):
        with TemporaryDirectory() as directory:
            source, target = Path(directory) / 'Scan.xmp', Path(directory) / 'Scan.tif.dop'
            set_file(source, self.xp, {ID_INVERT: True, ID_BW: False}, create_missing=True)
            result = transfer_files(source, target, self.xp, self.dp, create_missing=True)
            self.assertTrue(result.written)
            self.assertIs(PhotoLab10(dop.load(target)).get_prop(ID_BW), False)
            before = target.read_bytes()
            self.assertFalse(transfer_files(source, target, self.xp, self.dp).written)
            self.assertEqual(target.read_bytes(), before)
        profile = apply_override(self.xp, {'schema_version': 1, 'profile': self.xp.id,
                                          'fields': {ID_BW: {'access': ['write']}}})
        with self.assertRaises(PropertyReadError):
            Lightroom6(xmp.loads(), profile=profile).get_prop(ID_BW, False)

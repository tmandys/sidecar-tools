"""Canonical property access, capabilities, explicit edits and conversion."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from sidecar_tools import dop, xmp
from sidecar_tools.adapters import PhotoLab10, Lightroom6, ID_BW, ID_INVERT, ID_ORIENTATION, ID_LABEL
from sidecar_tools.properties import (PropertyAccess, PropertyReadError, PropertyError,
                                      UnsupportedPropertyError, set_properties, set_file)
from sidecar_tools.mappings import get_catalog, get_profile, apply_override, MappingProfileError
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_documents, transfer_files
from sidecar_tools.__main__ import main


class PropertyTests(unittest.TestCase):
    def setUp(self):
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')

    def test_generic_api_values_missing_defaults_and_read_errors(self):
        for adapter in (PhotoLab10(dop_document(self.dp, 'Scan.tif')), Lightroom6(xmp.loads())):
            self.assertIsNone(adapter.get_prop(ID_ORIENTATION))
            sentinel = object()
            self.assertIs(adapter.get_prop(ID_ORIENTATION, sentinel), sentinel)
            for key, value in ((ID_ORIENTATION, 7), (ID_LABEL, ''), ('iptc.description', 'Kůň & jezdec')):
                adapter.set_prop(key, value)
                self.assertEqual(adapter.get_prop(key, 'fallback'), value)
            for key in (ID_BW, ID_INVERT):
                self.assertEqual(adapter.prop_capabilities(key), {'read', 'write'})
                adapter.set_prop(key, True)
                self.assertIs(adapter.get_prop(key, False), True)
                with self.assertRaises(PropertyError):
                    adapter.set_prop(key, 1)
            with self.assertRaises(MappingProfileError):
                adapter.get_prop('unknown.id', 'fallback')
        packet = xmp.loads()
        packet.set_property(xmp.TIFF, 'Orientation', 'bad')
        with self.assertRaises(PropertyReadError):
            Lightroom6(packet).get_prop(ID_ORIENTATION, 1)

    def test_catalog_profile_access_and_scalar_override(self):
        self.assertEqual(get_catalog().field(ID_BW).logical_type, 'boolean')
        props = [prop.to_dict() for prop in self.xp.field(ID_LABEL).properties]
        props[0]['path'] = ['photoshop:CustomLabel']
        profile = apply_override(self.xp, {'schema_version': 1, 'profile': self.xp.id,
            'fields': {ID_LABEL: {'properties': props}}})
        packet = xmp.loads()
        adapter = Lightroom6(packet, profile=profile)
        adapter.set_prop(ID_LABEL, 'custom')
        self.assertEqual(packet.get_property(xmp.PHOTOSHOP, 'CustomLabel'), 'custom')
        self.assertFalse(packet.does_property_exist(xmp.XMP, 'Label'))
        self.assertEqual(adapter.get_prop(ID_LABEL), 'custom')

    def test_readonly_and_disabled_overrides_and_recipe_path_guard(self):
        # Scalar redirection uses an otherwise unbound property, avoiding overlap.
        for patch in ({'enabled': False}, {'access': ['read']}):
            profile = apply_override(self.xp, {'schema_version': 1, 'profile': self.xp.id,
                                               'fields': {ID_LABEL: patch}})
            with self.assertRaises(UnsupportedPropertyError):
                Lightroom6(xmp.loads(), profile=profile).set_prop(ID_LABEL, 'Red')
        props = [prop.to_dict() for prop in self.xp.field(ID_BW).properties]
        props[0]['path'] = ['crs:TestSaturation']
        profile = apply_override(self.xp, {'schema_version': 1, 'profile': self.xp.id,
                                           'fields': {ID_BW: {'properties': props}}})
        packet = xmp.loads()
        before = xmp.dumps(packet)
        with self.assertRaises(PropertyError):
            Lightroom6(packet, profile=profile).set_prop(ID_BW, True)
        self.assertEqual(xmp.dumps(packet), before)

    def test_transactional_multi_property_edit_and_noop(self):
        for profile, document, serialize in ((self.dp, dop_document(self.dp, 'Scan.tif'), dop.dumps),
                                             (self.xp, xmp.loads(), xmp.dumps)):
            before = serialize(document)
            with self.assertRaises(ValueError):
                set_properties(document, profile, {ID_BW: True, ID_ORIENTATION: 9})
            self.assertEqual(serialize(document), before)
            values = {ID_ORIENTATION: 8, ID_BW: True, ID_INVERT: True, ID_LABEL: 'Red'}
            result = set_properties(document, profile, values)
            self.assertEqual(serialize(document), before)
            self.assertEqual({row['field_id'] for row in result.changes}, set(values))
            self.assertEqual(set_properties(result.document, profile, values).changes, [])

    def test_same_format_conversion_skips_unreadable_recipes_even_with_delete(self):
        for profile, initial in ((self.dp, dop_document(self.dp, 'Scan.tif')), (self.xp, xmp.loads())):
            source = set_properties(initial, profile, {ID_ORIENTATION: 7}).document
            target = set_properties(initial, profile, {ID_BW: True, ID_INVERT: True}).document
            result = transfer_documents(source, target, profile, profile, delete_missing=True)
            self.assertEqual(PropertyAccess(result.document, profile).get_prop(ID_ORIENTATION), 7)
            self.assertTrue(any(row['field_id'] == ID_BW and row['reason'] == 'missing-source-recipe-preserved'
                                for row in result.skipped))
            self.assertEqual(set_properties(result.document, profile, {ID_BW: True, ID_INVERT: True}).changes, [])

    def test_cli_create_dry_run_atomic_failure_and_transfer_aliases(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / 'Scan.tif.dop'
            command = ['set', str(target), '--profile', self.dp.id, '--create-missing',
                       '--set', ID_BW + '=true', '--set', ID_ORIENTATION + '=8']
            with redirect_stdout(StringIO()):
                self.assertEqual(main(command + ['--dry-run']), 0)
                self.assertFalse(target.exists())
                self.assertEqual(main(command), 0)
            self.assertEqual(PhotoLab10(dop.load(target)).get_prop(ID_ORIENTATION), 8)
            before = target.read_bytes()
            with self.assertRaises(ValueError):
                set_file(target, self.dp, {ID_LABEL: 'Blue', ID_ORIENTATION: 9})
            self.assertEqual(target.read_bytes(), before)
            other = Path(directory) / 'Scan.xmp'
            result = transfer_files(target, other, self.dp, self.xp, create_missing=True,
                                    bw=True, properties={ID_ORIENTATION: 1})
            self.assertEqual(Lightroom6(result.document).get_prop(ID_ORIENTATION), 1)
            self.assertEqual(result.document.get_property(xmp.CAMERA_RAW, 'Saturation'), '-100')
            copied = Path(directory) / 'Copy.xmp'
            with redirect_stdout(StringIO()):
                self.assertEqual(main(['transfer', 'xmp-to-xmp', str(other), str(copied),
                                       '--create-missing', '--set', ID_LABEL + '="Green"']), 0)
            self.assertEqual(Lightroom6(xmp.load(copied)).get_prop(ID_LABEL), 'Green')
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                main(command + ['--set', ID_BW + '=false'])


if __name__ == '__main__':
    unittest.main()

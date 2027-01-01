"""Read-only CLI property reports with explicit present/missing/error states."""
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sidecar_tools import dop, xmp
from sidecar_tools.__main__ import main
from sidecar_tools.mappings import get_profile
from sidecar_tools.properties import set_file, get_file, ID_BW, ID_INVERT, ID_ORIENTATION, ID_LABEL, ID_RATING


class GetCliTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')

    def invoke(self, path, profile, *options):
        output = StringIO()
        with redirect_stdout(output):
            code = main(['get', str(path), '--profile', profile.id, '--format', 'json', *options])
        return code, json.loads(output.getvalue())

    def test_single_values_types_and_missing_for_both_formats(self):
        values = {ID_ORIENTATION: 8, ID_BW: False, ID_INVERT: True, ID_LABEL: '',
                  ID_RATING: 0, 'iptc.description': 'Kůň\n& jezdec'}
        for profile, filename in ((self.dp, 'Scan.tif.dop'), (self.xp, 'Scan.xmp')):
            path = self.folder / filename
            set_file(path, profile, values, create_missing=True)
            before, timestamp = path.read_bytes(), path.stat().st_mtime_ns
            for field_id, value in values.items():
                code, report = self.invoke(path, profile, '--field', field_id)
                self.assertEqual(code, 0)
                self.assertEqual(report['fields'], [{'field_id': field_id, 'status': 'present', 'value': value}])
                self.assertIs(type(report['fields'][0]['value']), type(value))
            code, report = self.invoke(path, profile, 'iptc.creatorNames')
            self.assertEqual(code, 0)
            self.assertEqual(report['fields'][0]['status'], 'missing')
            self.assertIsNone(report['fields'][0]['value'])
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(path.stat().st_mtime_ns, timestamp)

    def test_all_fields_continue_after_decode_error(self):
        path = self.folder / 'Scan.xmp'
        packet = xmp.loads()
        packet.set_property(xmp.CAMERA_RAW, 'Saturation', '-50')
        packet.set_property(xmp.TIFF, 'Orientation', '7')
        xmp.dump(packet, path)
        code, report = self.invoke(path, self.xp)
        self.assertEqual(code, 1)
        self.assertEqual(report['failed'], 1)
        rows = {row['field_id']: row for row in report['fields']}
        self.assertEqual(rows[ID_BW]['status'], 'error')
        self.assertIn('error', rows[ID_BW])
        self.assertNotIn('value', rows[ID_BW])
        self.assertEqual(rows[ID_ORIENTATION]['value'], 7)
        self.assertEqual(rows[ID_LABEL]['status'], 'missing')
        self.assertIn('photo.gpsLatitude', rows)
        code, report = self.invoke(path, self.xp, '--field', ID_BW)
        self.assertEqual(code, 1)
        self.assertEqual(report['fields'][0]['status'], 'error')

    def test_unknown_unsupported_and_override_access(self):
        path = self.folder / 'Scan.xmp'
        packet = xmp.loads()
        packet.set_property(xmp.PHOTOSHOP, 'CustomLabel', 'Purple')
        xmp.dump(packet, path)
        for field_id in ('unknown.id', 'photo.hierarchicalKeywords'):
            code, report = self.invoke(path, self.xp, '--field', field_id)
            self.assertEqual(code, 1)
            self.assertEqual(report['fields'][0]['status'], 'error')
        properties = [prop.to_dict() for prop in self.xp.field(ID_LABEL).properties]
        properties[0]['path'] = ['photoshop:CustomLabel']
        override = self.folder / 'override.json'
        override.write_text(json.dumps({'schema_version': 1, 'profile': self.xp.id, 'fields': {
            ID_LABEL: {'properties': properties}, ID_BW: {'access': ['write']}, ID_ORIENTATION: {'enabled': False}
        }}), encoding='utf-8')
        code, report = self.invoke(path, self.xp, '--override', str(override))
        self.assertEqual(code, 0)
        rows = {row['field_id']: row for row in report['fields']}
        self.assertEqual(rows[ID_LABEL]['value'], 'Purple')
        self.assertNotIn(ID_BW, rows)
        self.assertNotIn(ID_ORIENTATION, rows)
        self.assertTrue(report['overrides'])
        for field_id in (ID_BW, ID_ORIENTATION):
            code, report = self.invoke(path, self.xp, '--override', str(override), '--field', field_id)
            self.assertEqual(code, 1)

    def test_virtual_copy_and_table_output(self):
        path = self.folder / 'Scan.tif.dop'
        set_file(path, self.dp, {ID_ORIENTATION: 1}, create_missing=True)
        document = dop.load(path)
        items = document['Sidecar']['Source']['Items']
        copied = deepcopy(items.sequence()[0])
        copied['Orientation'] = 7
        items.entries.append(dop.Entry(None, copied))
        dop.dump(document, path)
        code, report = self.invoke(path, self.dp, '--field', ID_ORIENTATION, '--item-index', '1')
        self.assertEqual(code, 0)
        self.assertEqual(report['fields'][0]['value'], 7)
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(['get', str(path), ID_ORIENTATION, '--profile', self.dp.id]), 0)
        self.assertIn('Field ID', output.getvalue())
        self.assertIn('present', output.getvalue())
        self.assertIn(ID_ORIENTATION, output.getvalue())

    def test_invalid_files_and_arguments_fail_without_writing(self):
        path = self.folder / 'Scan.xmp'
        for content in ('', '<broken'):
            path.write_text(content, encoding='utf-8')
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as failure:
                self.invoke(path, self.xp)
            self.assertEqual(failure.exception.code, 2)
            self.assertEqual(path.read_text(encoding='utf-8'), content)
        path.unlink()
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            self.invoke(path, self.xp)
        self.assertFalse(path.exists())
        xmp.dump(xmp.loads(), path)
        for options in (('--item-index', '1'), (ID_LABEL, '--field', ID_BW)):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                self.invoke(path, self.xp, *options)
        self.assertEqual(get_file(path, self.xp, ID_LABEL)['fields'][0]['status'], 'missing')


if __name__ == '__main__':
    unittest.main()

"""CLI property globs, per-file detection and safe multi-file writes."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sidecar_tools import xmp
from sidecar_tools.__main__ import main
from sidecar_tools.mappings import get_profile
from sidecar_tools.properties import get_file, set_file, ID_ORIENTATION, ID_LABEL


class PropertyBatchTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')

    def create(self, name, orientation=1):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        profile = self.dp if path.suffix == '.dop' else self.xp
        set_file(path, profile, {ID_ORIENTATION: orientation}, create_missing=True)
        return path

    def cli(self, *args):
        output = StringIO()
        with redirect_stdout(output):
            code = main([*args, '--format', 'json'])
        return code, json.loads(output.getvalue())

    def test_recursive_mixed_globs_deduplicate_and_detect_each_file(self):
        a = self.create('a/Scan.tif.dop', 8)
        b = self.create('b/Scan.xmp', 7)
        c = self.create('c/Scan.xmp', 1)
        before = {path: path.read_bytes() for path in (a, b, c)}
        code, report = self.cli('get', str(self.root / '**/*.dop'), str(self.root / '**/*.xmp'),
                                str(b), '--field', ID_ORIENTATION)
        self.assertEqual(code, 0)
        self.assertEqual(report['planned'], 3)
        self.assertEqual(report['written'], 0)
        self.assertEqual([row['fields'][0]['value'] for row in report['files']], [8, 7, 1])
        self.assertEqual([row['profile'] for row in report['files']], [self.dp.id, self.xp.id, self.xp.id])
        self.assertEqual(report['files'][0]['profile_selection']['method'], 'dop-software-version')
        self.assertEqual(report['files'][1]['profile_selection']['method'], 'xmp-format-default')
        for path in (a, b, c):
            self.assertEqual(path.read_bytes(), before[path])
        code, all_fields = self.cli('get', str(self.root / '**/*.xmp'))
        self.assertEqual(code, 0)
        self.assertGreater(len(all_fields['files'][0]['fields']), 1)

    def test_set_dry_run_noop_and_multiple_paths_with_interspersed_options(self):
        a, b = self.create('A.tif.dop'), self.create('B.xmp')
        before = {path: path.read_bytes() for path in (a, b)}
        command = ['set', str(a), '--set', ID_ORIENTATION + '=8', str(b)]
        code, report = self.cli(*command, '--dry-run')
        self.assertEqual(code, 0)
        self.assertEqual(report['written'], 0)
        for path in (a, b):
            self.assertEqual(path.read_bytes(), before[path])
        code, report = self.cli(*command)
        self.assertEqual((code, report['written']), (0, 2))
        for path in (a, b):
            self.assertEqual(get_file(path, field_id=ID_ORIENTATION)['fields'][0]['value'], 8)
        self.assertEqual(self.cli(*command)[1]['written'], 0)

    def test_get_set_errors_stop_or_continue_without_touching_failed_file(self):
        for operation in ('get', 'set'):
            with self.subTest(operation=operation):
                a, b, c = (self.create(f'{operation}/{letter}.xmp') for letter in 'ABC')
                b.write_text('<broken', encoding='utf-8')
                options = ['--field', ID_ORIENTATION] if operation == 'get' else ['--set', ID_ORIENTATION + '=7']
                code, report = self.cli(operation, str(self.root / operation / '*.xmp'), *options)
                self.assertEqual((code, report['failed'], report['not_processed']), (1, 1, 1))
                self.assertEqual(b.read_text(encoding='utf-8'), '<broken')
                self.assertEqual(get_file(c, field_id=ID_ORIENTATION)['fields'][0]['value'], 1)
                code, report = self.cli(operation, str(self.root / operation / '*.xmp'), *options,
                                       '--continue-on-error', '--profile', self.xp.id)
                self.assertEqual((code, report['failed'], report['not_processed']), (1, 1, 0))
                self.assertEqual(report['files'][1]['status'], 'error')
                self.assertIn('error', report['files'][1])
                self.assertEqual(b.read_text(encoding='utf-8'), '<broken')

    def test_decode_errors_remain_structured_and_explicit_profiles_overrides_work(self):
        a, b = self.create('A.xmp'), self.create('B.xmp')
        packet = xmp.load(a)
        packet.set_property(xmp.CAMERA_RAW, 'Saturation', '-50')
        xmp.dump(packet, a)
        code, report = self.cli('get', str(self.root / '*.xmp'), '--field', 'development.bw', '--continue-on-error')
        self.assertEqual(code, 1)
        self.assertEqual(report['files'][0]['fields'][0]['status'], 'error')
        self.assertEqual(report['files'][1]['fields'][0]['status'], 'missing')
        for path in (a, b):
            packet = xmp.load(path)
            packet.set_property(xmp.XMP, 'CreatorTool', 'Unsupported editor')
            xmp.dump(packet, path)
        props = [prop.to_dict() for prop in self.xp.field(ID_LABEL).properties]
        props[0]['path'] = ['photoshop:CustomLabel']
        override = self.root / 'override.json'
        override.write_text(json.dumps({'schema_version': 1, 'profile': self.xp.id,
                                       'fields': {ID_LABEL: {'properties': props}}}), encoding='utf-8')
        code, report = self.cli('set', str(self.root / '*.xmp'), '--profile', self.xp.id,
                               '--override', str(override), '--set', ID_LABEL + '="Green"')
        self.assertEqual(code, 0)
        for row in report['files']:
            self.assertEqual(row['profile_selection']['method'], 'explicit')
            self.assertEqual(row['overrides'], [str(override)])
            self.assertEqual(xmp.load(row['path']).get_property(xmp.PHOTOSHOP, 'CustomLabel'), 'Green')

    def test_preflight_unmatched_globs_and_literal_creation(self):
        path = self.create('Existing.xmp')
        before = path.read_bytes()
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as failure:
            self.cli('set', str(path), str(self.root / 'no-match*.xmp'), '--create-missing', '--set', ID_ORIENTATION + '=8')
        self.assertEqual(failure.exception.code, 2)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((self.root / 'no-match*.xmp').exists())
        a, b = self.root / 'New.tif.dop', self.root / 'New.xmp'
        code, report = self.cli('set', str(a), str(b), '--create-missing', '--set', ID_ORIENTATION + '=7')
        self.assertEqual((code, report['written']), (0, 2))
        self.assertTrue(all(row['created'] for row in report['files']))
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            self.cli('set', str(a), str(b), '--image-name', 'Same.tif', '--set', ID_ORIENTATION + '=1')

    def test_legacy_single_file_id_literal_brackets_and_glob_single_match(self):
        path = self.create('[Scan].xmp', 8)
        code, single = self.cli('get', str(path), ID_ORIENTATION)
        self.assertEqual(code, 0)
        self.assertNotIn('files', single)
        self.assertEqual(single['fields'][0]['value'], 8)
        code, batch = self.cli('get', str(self.root / '*.xmp'), ID_ORIENTATION)
        self.assertEqual(code, 0)
        self.assertEqual(batch['planned'], 1)
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            self.cli('get', str(path), '--typo')


if __name__ == '__main__':
    unittest.main()

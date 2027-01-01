"""Independent profile selection for every source and destination in a batch."""
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from sidecar_tools import dop, xmp
from sidecar_tools.__main__ import main
from sidecar_tools.transfer_batch import transfer_batch
from sidecar_tools.mappings import get_profile, MappingProfileError
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_files


class TransferDetectionTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')

    def dop_file(self, name, profile=None):
        path = self.folder / name
        document = dop_document(self.dp, 'Scan.tif')
        if profile is not None:
            document['Sidecar']['Software'] = profile.application + ' ' + profile.versions[0]
        dop.dump(document, path)
        return path

    def xmp_file(self, name, marker=None):
        path = self.folder / name
        packet = xmp.loads()
        if marker:
            packet.set_property(xmp.XMP, 'CreatorTool', marker)
        xmp.dump(packet, path)
        return path

    def cli(self, *args):
        output = StringIO()
        with redirect_stdout(output):
            code = main([*args, '--format', 'json'])
        return code, json.loads(output.getvalue())

    def test_transfer_cli_detects_both_sides_and_new_target(self):
        source = self.dop_file('Scan.tif.dop')
        target = self.folder / 'Scan.xmp'
        code, report = self.cli('transfer', 'dop-to-xmp', str(source), str(target), '--create-missing', '--dry-run')
        self.assertEqual(code, 0)
        self.assertEqual(report['source_profile_selection']['method'], 'dop-software-version')
        self.assertEqual(report['target_profile_selection']['method'], 'new-file-format-default')
        self.assertFalse(target.exists())
        self.assertTrue(transfer_files(source, target, create_missing=True).written)
        code, report = self.cli('transfer', 'dop-to-xmp', str(source), str(target))
        self.assertEqual(report['target_profile_selection']['method'], 'xmp-format-default')
        self.assertFalse(report['written'])

    def test_explicit_profiles_win_independently_on_source_and_target(self):
        document = self.dop_file('Scan.tif.dop')
        packet = self.xmp_file('Scan.xmp', 'Unsupported editor 99')
        before = packet.read_bytes()
        with self.assertRaises(MappingProfileError):
            transfer_files(document, packet)
        self.assertEqual(packet.read_bytes(), before)
        code, report = self.cli('transfer', 'dop-to-xmp', str(document), str(packet), '--target-profile', self.xp.id)
        self.assertEqual(code, 0)
        self.assertEqual(report['source_profile_selection']['method'], 'dop-software-version')
        self.assertEqual(report['target_profile_selection']['method'], 'explicit')
        code, report = self.cli('transfer', 'xmp-to-dop', str(packet), str(document), '--source-profile', self.xp.id)
        self.assertEqual(code, 0)
        self.assertEqual(report['source_profile_selection']['method'], 'explicit')
        self.assertEqual(report['target_profile_selection']['method'], 'dop-software-version')
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            main(['transfer', 'xmp-to-dop', str(document), str(packet)])

    def test_batch_selects_different_source_and_target_profiles_per_pair(self):
        # Additional test profiles model future supported versions without
        # claiming that those versions are bundled/verified today.
        dp2 = replace(self.dp, id='test-photolab-10.5', versions=('10.5',))
        xp2 = replace(self.xp, id='test-lightroom-6.15', versions=('6.15',))
        self.dop_file('A.tif.dop')
        self.dop_file('B.tif.dop', dp2)
        self.xmp_file('A.xmp', 'Adobe Photoshop Lightroom 6.14')
        self.xmp_file('B.xmp', 'Adobe Photoshop Lightroom 6.15')
        registry = {profile.id: profile for profile in (self.dp, dp2, self.xp, xp2)}
        with patch('sidecar_tools.detection.list_profiles', return_value=tuple(registry)), \
             patch('sidecar_tools.detection.get_profile', side_effect=lambda name, **kwargs: registry[name]):
            code, report = self.cli('transfer', 'dop-to-xmp', str(self.folder / '*.dop'), '--dry-run')
        self.assertEqual(code, 0)
        self.assertEqual([(row['source_profile'], row['target_profile']) for row in report['files']],
                         [(self.dp.id, self.xp.id), (dp2.id, xp2.id)])
        for row in report['files']:
            self.assertEqual(row['source_profile_selection']['method'], 'dop-software-version')
            self.assertEqual(row['target_profile_selection']['method'], 'xmp-application-metadata')
        self.assertNotIn('source_profile', report)  # No misleading global profile.

    def test_batch_explicit_override_and_per_file_mapping_overrides(self):
        self.xmp_file('A.xmp', 'Unsupported editor 99')
        self.xmp_file('B.xmp', 'Another editor 42')
        self.dop_file('A.tif.dop')
        self.dop_file('B.tif.dop')
        override = self.folder / 'override.json'
        override.write_text(json.dumps({'schema_version': 1, 'profile': self.dp.id,
                                       'fields': {'photo.orientation': {'enabled': False}}}), encoding='utf-8')
        code, report = self.cli('transfer', 'xmp-to-dop', str(self.folder / '*.xmp'),
                               '--source-profile', self.xp.id, '--target-override', str(override))
        self.assertEqual(code, 0)
        for row in report['files']:
            self.assertEqual(row['source_profile_selection']['method'], 'explicit')
            self.assertEqual(row['target_profile_selection']['method'], 'dop-software-version')
            self.assertEqual(row['target_overrides'], [str(override)])
            self.assertIn({'field_id': 'photo.orientation', 'reason': 'disabled'}, row['skipped'])

    def test_unknown_second_profile_continue_or_stop_preserves_failed_file(self):
        for letter in 'ABC':
            self.dop_file(f'{letter}.tif.dop')
        target = self.xmp_file('B.xmp', 'Unsupported editor 99')
        before = target.read_bytes()
        code, report = self.cli('transfer', 'dop-to-xmp', str(self.folder / '*.dop'), '--create-missing')
        self.assertEqual(code, 1)
        self.assertEqual((report['written'], report['failed'], report['not_processed']), (1, 1, 1))
        self.assertFalse((self.folder / 'C.xmp').exists())
        self.assertEqual(target.read_bytes(), before)
        code, report = self.cli('transfer', 'dop-to-xmp', str(self.folder / '*.dop'),
                               '--create-missing', '--continue-on-error')
        self.assertEqual(code, 1)
        self.assertEqual((report['failed'], report['not_processed']), (1, 0))
        self.assertTrue((self.folder / 'C.xmp').exists())
        self.assertEqual(target.read_bytes(), before)
        code, report = self.cli('transfer', 'dop-to-xmp', str(self.folder / '*.dop'),
                               '--target-profile', self.xp.id)
        self.assertEqual(code, 0)
        for row in report['files']:
            self.assertEqual(row['source_profile_selection']['method'], 'dop-software-version')
            self.assertEqual(row['target_profile_selection']['method'], 'explicit')

    def test_wrong_content_format_and_failed_detection_do_not_create_output_folder(self):
        source = self.folder / 'Bad.dop'
        xmp.dump(xmp.loads(), source)  # Extension must not override content evidence.
        output = self.folder / 'out'
        report = transfer_batch([str(source)], direction='dop-to-xmp', target_dir=output, create_missing=True)
        self.assertEqual(report['failed'], 1)
        self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()

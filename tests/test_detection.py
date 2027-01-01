"""Profile selection uses content evidence; defaults are explicit in reports."""
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from sidecar_tools import xmp
from sidecar_tools.detection import detect_profile, resolve_profile
from sidecar_tools.mappings import get_profile, MappingProfileError
from sidecar_tools.properties import get_file
from sidecar_tools.__main__ import main


FIXTURES = Path(__file__).parent / 'fixtures'


class DetectionTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')

    def test_real_dop_and_lightroom_fixtures(self):
        path = FIXTURES / 'photolab/10.4/TestBW_pos.jpg.dop'
        profile, selection = resolve_profile(path)
        self.assertEqual(profile.id, self.dp.id)
        self.assertEqual(selection['method'], 'dop-software-version')
        self.assertEqual(selection['evidence'], ['DxO PhotoLab 10.4', '21.0'])
        mislabeled = self.folder / 'source.xmp'
        mislabeled.write_bytes(path.read_bytes())
        self.assertEqual(detect_profile(mislabeled).id, self.dp.id)
        profile, selection = resolve_profile(FIXTURES / 'lightroom/6/Horse.xmp')
        self.assertEqual(profile.id, self.xp.id)
        self.assertEqual(selection['method'], 'xmp-application-metadata')
        self.assertIn('Adobe Photoshop Lightroom 6.14 (Windows)', selection['evidence'])

    def test_unmarked_xmp_uses_reported_unique_format_default(self):
        path = FIXTURES / 'xmp-recipes/negative.xmp'
        profile, selection = resolve_profile(path)
        self.assertEqual(profile.id, self.xp.id)
        self.assertEqual(selection, {'method': 'xmp-format-default', 'evidence': []})
        report = get_file(path, field_id='development.invert')
        self.assertTrue(report['fields'][0]['value'])
        self.assertEqual(report['profile_selection'], selection)
        other = replace(self.xp, id='another-xmp-profile', versions=('7.0',))
        with patch('sidecar_tools.detection.list_profiles', return_value=(self.xp.id, other.id)), \
             patch('sidecar_tools.detection.get_profile', side_effect=lambda name, **kwargs: {self.xp.id: self.xp, other.id: other}[name]):
            with self.assertRaises(MappingProfileError):
                detect_profile(path)

    def test_unknown_dop_versions_never_fall_back(self):
        text = (FIXTURES / 'photolab/10.4/TestBW_pos.jpg.dop').read_text(encoding='utf-8')
        path = self.folder / 'Scan.dop'
        for modified in (text.replace('PhotoLab 10.4', 'PhotoLab 11.0'),
                         text.replace('Version = "21.0"', 'Version = "99.0"')):
            path.write_text(modified, encoding='utf-8')
            with self.assertRaises(MappingProfileError):
                detect_profile(path)
        for malformed in ('', 'Not a sidecar', '<unrelated/>', '<!DOCTYPE x><x/>'):
            path.write_text(malformed, encoding='utf-8')
            with self.assertRaises(MappingProfileError):
                detect_profile(path)

    def test_creator_tool_conflicts_and_explicit_override(self):
        path = self.folder / 'Scan.xmp'
        packet = xmp.loads()
        packet.set_property(xmp.XMP, 'CreatorTool', 'Adobe Photoshop Lightroom 6.14')
        xmp.dump(packet, path)
        self.assertEqual(resolve_profile(path)[1]['method'], 'xmp-application-metadata')
        packet.set_property(xmp.XMP, 'CreatorTool', 'Adobe Photoshop Lightroom 15.0')
        xmp.dump(packet, path)
        with self.assertRaises(MappingProfileError):
            detect_profile(path)
        profile, selection = resolve_profile(path, self.xp.id)
        self.assertEqual(profile.id, self.xp.id)
        self.assertEqual(selection['method'], 'explicit')
        # A current CreatorTool conflict is not hidden by a supported history entry.
        raw = (FIXTURES / 'lightroom/6/Horse.xmp').read_text(encoding='utf-8')
        packet = xmp.loads(raw)
        packet.set_property(xmp.XMP, 'CreatorTool', 'Other editor 1.0')
        xmp.dump(packet, path)
        with self.assertRaises(MappingProfileError):
            detect_profile(path)

    def test_only_latest_history_event_is_used(self):
        path = self.folder / 'Scan.xmp'
        path.write_text(f'''<rdf:RDF xmlns:rdf="{xmp.RDF}" xmlns:xmpMM="{xmp.XMP_MM}"
 xmlns:stEvt="{xmp.RESOURCE_EVENT}"><rdf:Description><xmpMM:History><rdf:Seq>
 <rdf:li stEvt:softwareAgent="Other editor 1.0"/>
 <rdf:li><rdf:Description><stEvt:softwareAgent>Adobe Photoshop Lightroom 6.14 (Windows)</stEvt:softwareAgent></rdf:Description></rdf:li>
 </rdf:Seq></xmpMM:History></rdf:Description></rdf:RDF>''', encoding='utf-8')
        self.assertEqual(detect_profile(path).id, self.xp.id)

    def test_cli_get_set_new_files_and_overrides(self):
        for filename, profile in (('Scan.tif.dop', self.dp), ('Scan.xmp', self.xp)):
            path = self.folder / filename
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(['set', str(path), '--create-missing', '--set', 'photo.orientation=8', '--format', 'json']), 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report['profile'], profile.id)
            self.assertEqual(report['profile_selection']['method'], 'new-file-format-default')
            before = path.read_bytes()
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(['get', str(path), 'photo.orientation', '--format', 'json']), 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report['fields'][0]['value'], 8)
            self.assertEqual(path.read_bytes(), before)
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(['get', str(path), 'photo.orientation', '--profile', profile.id, '--format', 'json']), 0)
            self.assertEqual(json.loads(output.getvalue())['profile_selection']['method'], 'explicit')
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            main(['set', str(self.folder / 'unknown.txt'), '--create-missing', '--set', 'photo.orientation=1'])
        self.assertFalse((self.folder / 'unknown.txt').exists())


if __name__ == '__main__':
    unittest.main()

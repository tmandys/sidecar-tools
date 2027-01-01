from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from sidecar_tools import dop, xmp
from sidecar_tools.transfer_batch import plan_batch, transfer_batch
from sidecar_tools.__main__ import main
from sidecar_tools.mappings import get_profile
from sidecar_tools.transfer import TransferError

FIXTURE = Path(__file__).parent / 'fixtures/photolab/10.4/Test01.jpg.dop'


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')

    def source(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(FIXTURE.read_bytes())
        return path

    def test_recursive_globs_deduplicate_and_preserve_relative_paths(self):
        first = self.source('input/a/Photo.CR2.dop')
        self.source('input/b/Other.NEF.dop')
        patterns = [str(self.root / 'input/**/*.dop'), str(first)]
        out = self.root / 'output'
        options = dict(target_dir=out, source_root=self.root / 'input', create_missing=True)
        preview = transfer_batch(patterns, self.dp, self.xp, dry_run=True, **options)
        self.assertEqual(preview['planned'], 2)
        self.assertFalse(out.exists())
        report = transfer_batch(patterns, self.dp, self.xp, **options)
        self.assertEqual(report['written'], 2)
        self.assertTrue((out / 'a/Photo.xmp').exists())
        self.assertTrue((out / 'b/Other.xmp').exists())
        self.assertEqual(transfer_batch(patterns, self.dp, self.xp, **options)['written'], 0)

    def test_collisions_unmatched_and_missing_targets_fail_before_writing(self):
        a = self.source('a/Photo.CR2.dop')
        b = self.source('b/Photo.NEF.dop')
        out = self.root / 'output'
        for patterns, options in (
            ([str(a), str(b)], dict(target_dir=out, create_missing=True)),
            ([str(a), str(self.root / 'missing/*.dop')], dict(create_missing=True)),
            ([str(a)], {}),
        ):
            with self.subTest(patterns=patterns), self.assertRaises(TransferError):
                transfer_batch(patterns, self.dp, self.xp, **options)
        self.assertFalse(out.exists())
        self.assertFalse(a.with_name('Photo.xmp').exists())

    def test_reverse_naming_requires_extension_or_unique_existing_dop(self):
        source = self.source('Photo.CR2.dop')
        transfer_batch([str(source)], self.dp, self.xp, create_missing=True)
        packet = self.root / 'Photo.xmp'
        self.assertEqual(plan_batch([str(packet)], 'xmp')[0].target, source)
        self.source('Photo.NEF.dop')
        with self.assertRaises(TransferError):
            plan_batch([str(packet)], 'xmp')
        report = transfer_batch([str(packet)], self.xp, self.dp, image_extension='.ARW', create_missing=True)
        self.assertEqual(report['written'], 1)
        self.assertTrue((self.root / 'Photo.ARW.dop').exists())

    def test_cli_override_json_and_runtime_failure_exit_code(self):
        source = self.source('Photo.CR2.dop')
        target = self.root / 'Photo.xmp'
        packet = xmp.loads()
        packet.set_localized_text('http://purl.org/dc/elements/1.1/', 'title', '', 'x-default', 'Keep')
        target.write_text(xmp.dumps(packet), encoding='utf-8')
        override = self.root / 'override.json'
        override.write_text(json.dumps({'schema_version':1,'profile':self.xp.id,'fields':{'iptc.title':{'enabled':False}}}))
        stream = StringIO()
        with redirect_stdout(stream):
            code = main(['transfer','dop-to-xmp',str(source),'--target-override',str(override),'--format','json'])
        self.assertEqual(code, 0)
        self.assertNotIn('backend', json.loads(stream.getvalue()))
        self.assertEqual(xmp.loads(target.read_text(encoding='utf-8')).get_localized_text('http://purl.org/dc/elements/1.1/', 'title', '', 'x-default'), 'Keep')
        bad = self.source('A-bad.CR2.dop')
        bad.write_text('broken')
        stream = StringIO()
        with redirect_stdout(stream):
            code = main(['transfer','dop-to-xmp',str(self.root/'*.dop'),'--create-missing','--continue-on-error','--format','json'])
        self.assertEqual(code, 1)
        report = json.loads(stream.getvalue())
        self.assertEqual(report['failed'], 1)
        self.assertEqual(report['not_processed'], 0)
        self.assertFalse((self.root/'A-bad.xmp').exists())

    def test_fail_fast_reports_unprocessed_files(self):
        a = self.source('A.CR2.dop')
        self.source('B.CR2.dop')
        a.write_text('invalid')
        report = transfer_batch([str(self.root/'*.dop')], self.dp, self.xp, create_missing=True)
        self.assertEqual((report['failed'], report['not_processed'], report['written']), (1, 1, 0))

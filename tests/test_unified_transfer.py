"""One transfer command for explicit files, automatic pairing and all directions."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sidecar_tools import dop, xmp
from sidecar_tools.__main__ import main
from sidecar_tools.adapters import PhotoLab10, Lightroom6
from sidecar_tools.transfer_batch import plan_batch, transfer_batch
from sidecar_tools.mappings import get_profile
from sidecar_tools.properties import set_properties
from sidecar_test_support import dop_document
from sidecar_tools.transfer import TransferError


class UnifiedTransferTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')

    def source(self, folder, name, fmt):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (name + ('.CR2.dop' if fmt == 'dop' else '.xmp'))
        values = {'iptc.title': name, 'iptc.imageRating': 4}
        if fmt == 'dop':
            dop.dump(dop_document(self.dp, name + '.CR2', properties=values), path)
        else:
            xmp.dump(set_properties(xmp.loads(), self.xp, values).document, path)
        return path

    def invoke(self, *args):
        output, error = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(error):
            try:
                code = main([*args, '--format', 'json'])
            except SystemExit as exc:
                return exc.code, error.getvalue()
        return code, json.loads(output.getvalue())

    def test_all_directions_globs_dry_run_and_filters(self):
        for sf, tf in [('dop', 'xmp'), ('xmp', 'dop'), ('dop', 'dop'), ('xmp', 'xmp')]:
            with self.subTest(source=sf, target=tf):
                root = self.root / (sf + '-' + tf)
                sources, targets = root / 'source', root / 'target'
                for name in ['A', 'B']:
                    self.source(sources, name, sf)
                args = ['transfer', f'{sf}-to-{tf}', str(sources / ('*.' + sf)),
                        '--target-dir', str(targets), '--create-missing', '--include', 'iptc.*',
                        '--exclude', 'iptc.imageRating']
                if sf == 'xmp' and tf == 'dop':
                    args += ['--image-extension', '.CR2']
                code, report = self.invoke(*args, '--dry-run')
                self.assertEqual(code, 0, report)
                self.assertEqual(report['planned'], 2)
                self.assertFalse(targets.exists())
                code, report = self.invoke(*args)
                self.assertEqual(code, 0, report)
                self.assertEqual(report['written'], 2)
                for name in ['A', 'B']:
                    path = targets / (name + ('.CR2.dop' if tf == 'dop' else '.xmp'))
                    adapter = PhotoLab10(dop.load(path)) if tf == 'dop' else Lightroom6(xmp.load(path))
                    self.assertEqual(adapter.get_prop('iptc.title'), name)
                    self.assertIsNone(adapter.get_prop('iptc.imageRating'))

    def test_single_automatic_legacy_and_explicit_target(self):
        source = self.source(self.root, 'A', 'dop')
        code, _ = self.invoke('transfer', 'dop-to-xmp', str(source))
        self.assertEqual(code, 2)  # Creation stays opt-in.
        code, report = self.invoke('transfer', 'dop-to-xmp', str(source), '--create-missing')
        self.assertEqual(code, 0, report)
        self.assertEqual(report['planned'], 1)
        for spelling in [('legacy.xmp',), ('--target', 'explicit.xmp')]:
            destination = self.root / spelling[-1]
            args = [str(destination)] if len(spelling) == 1 else ['--target', str(destination)]
            code, report = self.invoke('transfer', 'dop-to-xmp', str(source), *args, '--create-missing')
            self.assertEqual(code, 0, report)
            self.assertIn('changes', report)  # Preserve the exact-pair JSON shape.
            self.assertEqual(Lightroom6(xmp.load(destination)).get_prop('iptc.title'), 'A')

    def test_multiple_literals_and_same_format(self):
        a = self.source(self.root, 'A', 'dop')
        b = self.source(self.root, 'B', 'dop')
        code, report = self.invoke('transfer', 'dop-to-xmp', str(a), '--create-missing', str(b))
        self.assertEqual(code, 0, report)
        self.assertEqual(report['planned'], 2)
        code, report = self.invoke('transfer', 'dop-to-dop', str(a), str(b),
            '--target-dir', str(self.root / 'out'), '--create-missing')
        self.assertEqual(code, 0, report)
        self.assertEqual(report['written'], 2)

    def test_same_format_preflight_and_nested_pairing(self):
        a = self.source(self.root / 'inputs/a', 'Horse', 'dop')
        b = self.source(self.root / 'inputs/b', 'Horse', 'dop')
        pattern = str(self.root / 'inputs/**/*.dop')
        before = {p: p.read_bytes() for p in (a, b)}
        for options in [[], ['--target-dir', str(self.root / 'flat')],
                        ['--target-dir', str(a.parent)]]:
            code, _ = self.invoke('transfer', 'dop-to-dop', pattern, *options, '--create-missing')
            self.assertEqual(code, 2)
        self.assertFalse((self.root / 'flat').exists())
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content)
        code, report = self.invoke('transfer', 'dop-to-dop', pattern, str(a),
            '--source-root', str(self.root / 'inputs'), '--target-dir', str(self.root / 'nested'), '--create-missing')
        self.assertEqual(code, 0, report)
        self.assertEqual(report['planned'], 2)
        self.assertTrue((self.root / 'nested/a/Horse.CR2.dop').is_file())
        self.assertTrue((self.root / 'nested/b/Horse.CR2.dop').is_file())

    def test_conflicting_options_and_shared_image_name_rejected(self):
        source = self.source(self.root, 'A', 'xmp')
        self.source(self.root, 'B', 'xmp')
        for args in [
            [str(source), '--target', str(self.root / 'out.xmp'), '--target-dir', str(self.root / 'out')],
            [str(self.root / '*.xmp'), '--target', str(self.root / 'out.xmp')],
            [str(self.root / '*.xmp'), '--target-dir', str(self.root / 'out'), '--image-name', 'Wrong.CR2'],
            [str(source), '--target-dir', str(self.root / 'out'), '--image-extension', '.CR2'],
        ]:
            code, _ = self.invoke('transfer', 'xmp-to-xmp', *args, '--create-missing')
            self.assertEqual(code, 2)
        self.assertFalse((self.root / 'out').exists())

    def test_python_pairing_and_same_format_profile_inference(self):
        self.source(self.root, 'A', 'xmp')
        pairs = plan_batch([str(self.root / '*.xmp')], 'xmp', target_format='xmp',
                           target_dir=self.root / 'out', create_missing=True)
        self.assertEqual(pairs[0].target.name, 'A.xmp')
        result = transfer_batch([str(self.root / '*.xmp')], self.xp, self.xp,
                                target_dir=self.root / 'out', create_missing=True)
        self.assertEqual(result['written'], 1)
        self.assertEqual(result['files'][0]['target_profile'], self.xp.id)

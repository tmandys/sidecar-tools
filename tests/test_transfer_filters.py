"""Canonical-ID glob filters must also protect excluded destination metadata."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sidecar_tools import dop, xmp
from sidecar_tools.__main__ import main
from sidecar_tools.adapters import Lightroom6, PhotoLab10
from sidecar_tools.transfer_batch import transfer_batch
from sidecar_tools.mappings import get_profile
from sidecar_tools.properties import set_properties
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_documents, transfer_files, TransferError


class TransferFilterTests(unittest.TestCase):
    def setUp(self):
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')
        self.source = dop_document(self.dp, 'Horse.CR2', properties={
            'iptc.title': 'source', 'iptc.imageRating': 5, 'photo.colorLabel': 'Green',
            'photo.orientation': 8, 'development.bw': True, 'photo.selection': 'pick'})
        self.target = set_properties(xmp.loads(), self.xp, {
            'iptc.title': 'target', 'iptc.description': 'keep', 'iptc.imageRating': 1,
            'photo.colorLabel': 'Red', 'photo.orientation': 1, 'development.bw': False}).document

    def test_include_union_exclude_precedence_and_delete_missing(self):
        before = xmp.dumps(self.target)
        result = transfer_documents(self.source, self.target, self.dp, self.xp,
            include=['iptc.*', 'photo.color?abel'], exclude=['iptc.image[Rr]ating'], delete_missing=True)
        adapter = Lightroom6(result.document)
        self.assertEqual(adapter.get_prop('iptc.title'), 'source')
        self.assertIsNone(adapter.get_prop('iptc.description'))
        self.assertEqual(adapter.get_prop('iptc.imageRating'), 1)
        self.assertEqual(adapter.get_prop('photo.colorLabel'), 'Green')
        self.assertEqual(adapter.get_prop('photo.orientation'), 1)
        self.assertFalse(adapter.get_prop('development.bw'))
        self.assertEqual(xmp.dumps(self.target), before)
        self.assertIn({'field_id': 'iptc.imageRating', 'reason': 'excluded'}, result.skipped)
        self.assertIn({'field_id': 'development.bw', 'reason': 'not-included'}, result.skipped)

    def test_exclude_alone_preserves_missing_fields_and_skips_malformed_values(self):
        item = self.source['Sidecar']['Source']['Items'].sequence()[0]
        item['Orientation'] = 99
        result = transfer_documents(self.source, self.target, self.dp, self.xp,
            exclude=['photo.orientation', 'iptc.description'], delete_missing=True)
        adapter = Lightroom6(result.document)
        self.assertEqual(adapter.get_prop('photo.orientation'), 1)
        self.assertEqual(adapter.get_prop('iptc.description'), 'keep')
        self.assertTrue(adapter.get_prop('development.bw'))

    def test_case_sensitive_unmatched_and_invalid_patterns(self):
        result = transfer_documents(self.source, self.target, self.dp, self.xp, include='IPTC.*')
        self.assertEqual(result.changes, [])
        self.assertTrue(any('matches no field IDs' in w for w in result.warnings))
        for invalid in [None, 42, [''], ['  '], [1]]:
            with self.assertRaises(TransferError):
                transfer_documents(self.source, self.target, self.dp, self.xp, include=invalid)
        result = transfer_documents(self.source, self.target, self.dp, self.xp, exclude='*', delete_missing=True)
        self.assertEqual(result.changes, [])

    def test_dop_to_dop_selection_and_xmp_to_dop(self):
        target = dop_document(self.dp, 'Other.CR2', properties={'photo.selection': 'reject'})
        result = transfer_documents(self.source, target, self.dp, self.dp, include='photo.selection')
        self.assertEqual(PhotoLab10(result.document).get_prop('photo.selection'), 'pick')
        reverse = transfer_documents(self.target, target, self.xp, self.dp, include='iptc.title', delete_missing=True)
        adapter = PhotoLab10(reverse.document)
        self.assertEqual(adapter.get_prop('iptc.title'), 'target')
        self.assertEqual(adapter.get_prop('photo.selection'), 'reject')
        self.assertIsNone(adapter.get_prop('photo.colorLabel'))

    def test_files_cli_dry_run_and_explicit_updates(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / 'Horse.CR2.dop', root / 'Horse.xmp'
            dop.dump(self.source, source)
            xmp.dump(self.target, target)
            before = target.read_bytes()
            result = transfer_files(source, target, include='iptc.title', dry_run=True)
            self.assertEqual([c['field_id'] for c in result.changes], ['iptc.title'])
            self.assertEqual(target.read_bytes(), before)
            result = transfer_files(source, target, exclude='*', properties={'photo.colorLabel': 'Yellow'})
            self.assertEqual(Lightroom6(result.document).get_prop('photo.colorLabel'), 'Yellow')
            output = StringIO()
            with redirect_stdout(output):
                code = main(['transfer', 'dop-to-xmp', str(source), str(target),
                    '--include', 'iptc.*', '--include', 'photo.*', '--exclude', 'iptc.imageRating',
                    '--exclude', 'photo.*', '--format', 'json'])
            self.assertEqual(code, 0)
            self.assertEqual([c['field_id'] for c in json.loads(output.getvalue())['changes']], ['iptc.title'])

    def test_batch_generator_filters_and_cli(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ['A', 'B']:
                dop.dump(self.source, root / f'{name}.CR2.dop')
            pattern = str(root / '*.dop')
            result = transfer_batch([pattern], direction='dop-to-xmp', create_missing=True,
                include=(p for p in ['iptc.*']), exclude='iptc.title')
            self.assertEqual(result['written'], 2)
            for name in ['A', 'B']:
                adapter = Lightroom6(xmp.load(root / f'{name}.xmp'))
                self.assertEqual(adapter.get_prop('iptc.imageRating'), 5)
                self.assertIsNone(adapter.get_prop('iptc.title'))
            with redirect_stdout(StringIO()):
                code = main(['transfer', 'dop-to-xmp', pattern, '--include', 'iptc.title', '--exclude', 'photo.*'])
            self.assertEqual(code, 0)
            for name in ['A', 'B']:
                self.assertEqual(Lightroom6(xmp.load(root / f'{name}.xmp')).get_prop('iptc.title'), 'source')

"""Verified DOP selection states, unsupported XMP and shared CLI behavior."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sidecar_tools import dop, xmp
from sidecar_tools.adapters import PhotoLab10, Lightroom6, ID_SELECTION
from sidecar_tools.__main__ import main
from sidecar_tools.mappings import get_profile, apply_override
from sidecar_tools.properties import PropertyError, PropertyReadError, UnsupportedPropertyError
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_documents


def item(document):
    return document['Sidecar']['Source']['Items'].sequence()[0]


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')

    def test_api_roundtrip_missing_invalid_and_noop(self):
        document = dop_document(self.dp, 'Horse.CR2')
        adapter = PhotoLab10(document)
        self.assertEqual(adapter.get_prop(ID_SELECTION, 'absent'), 'absent')
        self.assertEqual(adapter.prop_capabilities(ID_SELECTION), {'read', 'write'})
        for value, code in [('pick', 0), ('reject', 1), ('none', 2)]:
            adapter.set_prop(ID_SELECTION, value)
            self.assertEqual(item(document)['ShouldProcess'], code)
            self.assertEqual(PhotoLab10(dop.loads(dop.dumps(document))).get_prop(ID_SELECTION), value)
            before = dop.dumps(document)
            adapter.set_prop(ID_SELECTION, value)
            self.assertEqual(dop.dumps(document), before)
        for value in [None, True, 0, 'flagged', 'PICK', [], {}]:
            before = dop.dumps(document)
            with self.assertRaises(PropertyError):
                adapter.set_prop(ID_SELECTION, value)
            self.assertEqual(dop.dumps(document), before)
        for raw in [True, -1, 3, '0', None]:
            item(document)['ShouldProcess'] = raw
            with self.assertRaises(PropertyReadError):
                adapter.get_prop(ID_SELECTION, 'fallback')

    def test_xmp_unsupported_and_transfer_preserves_rating(self):
        packet = xmp.loads()
        lr = Lightroom6(packet)
        for action in [lambda: lr.get_prop(ID_SELECTION), lambda: lr.set_prop(ID_SELECTION, 'reject')]:
            with self.assertRaises(UnsupportedPropertyError):
                action()
        source = dop_document(self.dp, 'Horse.CR2', properties={ID_SELECTION: 'reject', 'iptc.imageRating': 4})
        result = transfer_documents(source, packet, self.dp, self.xp)
        self.assertEqual(Lightroom6(result.document).get_prop('iptc.imageRating'), 4)
        self.assertIn({'field_id': ID_SELECTION, 'reason': 'not-mapped-on-both-sides'}, result.skipped)
        reverse = transfer_documents(xmp.loads(), source, self.xp, self.dp, delete_missing=True)
        self.assertEqual(PhotoLab10(reverse.document).get_prop(ID_SELECTION), 'reject')
        copied = transfer_documents(source, dop_document(self.dp, 'Other.CR2'), self.dp, self.dp)
        self.assertEqual(PhotoLab10(copied.document).get_prop(ID_SELECTION), 'reject')
        removed = transfer_documents(dop_document(self.dp, 'Other.CR2'), source, self.dp, self.dp, delete_missing=True)
        self.assertIsNone(PhotoLab10(removed.document).get_prop(ID_SELECTION))

    def test_override_path_and_access(self):
        props = [p.to_dict() for p in self.dp.field(ID_SELECTION).properties]
        props[0]['path'][-1] = 'CustomSelection'
        profile = apply_override(self.dp, {'schema_version': 1, 'profile': self.dp.id,
            'fields': {ID_SELECTION: {'properties': props}}})
        document = dop_document(self.dp, 'Horse.CR2')
        adapter = PhotoLab10(document, profile=profile)
        adapter.set_prop(ID_SELECTION, 'pick')
        self.assertEqual(item(document)['CustomSelection'], 0)
        self.assertEqual(adapter.get_prop(ID_SELECTION), 'pick')
        self.assertIsNone(PhotoLab10(document).get_prop(ID_SELECTION))
        readonly = apply_override(profile, {'schema_version': 1, 'profile': profile.id,
            'fields': {ID_SELECTION: {'access': ['read']}}})
        with self.assertRaises(UnsupportedPropertyError):
            PhotoLab10(document, profile=readonly).set_prop(ID_SELECTION, 'none')

    def test_cli_glob_set_get_and_xmp_error(self):
        def invoke(args):
            output, error = StringIO(), StringIO()
            with redirect_stdout(output), redirect_stderr(error):
                try:
                    code = main(args)
                except SystemExit as exc:
                    code = exc.code
            return code, output.getvalue()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ['A.CR2.dop', 'B.CR2.dop']:
                dop.dump(dop_document(self.dp, name[:-4]), root / name)
            pattern = str(root / '*.dop')
            for state in ['pick', 'reject', 'none']:
                code, _ = invoke(['set', pattern, '--set', f'{ID_SELECTION}={json.dumps(state)}'])
                self.assertEqual(code, 0)
                code, output = invoke(['get', str(root / 'A.CR2.dop'), '--field', ID_SELECTION, '--format', 'json'])
                self.assertEqual(code, 0)
                self.assertEqual(json.loads(output)['fields'][0]['value'], state)
                self.assertEqual(PhotoLab10(dop.load(root / 'B.CR2.dop')).get_prop(ID_SELECTION), state)
            code, output = invoke(['get', str(root / 'A.CR2.dop'), '--format', 'json'])
            self.assertEqual(code, 0)
            self.assertIn(ID_SELECTION, [f['field_id'] for f in json.loads(output)['fields']])
            path = root / 'A.xmp'
            xmp.dump(xmp.loads(), path)
            before = path.read_bytes()
            self.assertNotEqual(invoke(['set', str(path), '--set', f'{ID_SELECTION}="pick"'])[0], 0)
            code, output = invoke(['get', str(path), '--field', ID_SELECTION, '--format', 'json'])
            self.assertNotEqual(code, 0)
            self.assertEqual(json.loads(output)['fields'][0]['status'], 'error')
            self.assertEqual(path.read_bytes(), before)

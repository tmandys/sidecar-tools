"""Semantic DOP writes refresh times without changing identity or no-op files."""
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from sidecar_tools import dop, xmp
from sidecar_tools.adapters import PhotoLab10
from sidecar_tools.metadata import Metadata
from sidecar_tools.mappings import get_profile
from sidecar_tools.properties import set_file, PropertyError
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_documents
from sidecar_tools.__main__ import main

STAMP = '2030-02-03T04:05:06Z'


def item(document, index=0):
    return document['Sidecar']['Source']['Items'].sequence()[index]


class DopTimestampTests(unittest.TestCase):
    def setUp(self):
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')
        clock = patch('sidecar_tools._dop_changes.datetime')
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.clock.now.return_value = datetime(2030, 2, 3, 4, 5, 6, tzinfo=timezone.utc)

    def test_generic_and_direct_adapter_writes_preserve_identity_and_noop(self):
        operations = [lambda a: a.set_prop('iptc.title','Title'),
                      lambda a: a.write_metadata(Metadata(3,'Green')),
                      lambda a: a.write_orientation(8),
                      lambda a: a.write_invert(True), lambda a: a.write_bw(True)]
        for operation in operations:
            doc = dop_document(self.dp,'Horse.CR2')
            identity = (doc['Sidecar']['Source']['Uuid'],item(doc)['Uuid'],item(doc)['CreationDate'])
            adapter = PhotoLab10(doc)
            operation(adapter)
            self.assertEqual(item(doc)['ModificationDate'],STAMP)
            self.assertEqual(doc['Sidecar']['Date'],STAMP)
            self.assertEqual((doc['Sidecar']['Source']['Uuid'],item(doc)['Uuid'],item(doc)['CreationDate']),identity)
            before = dop.dumps(doc)
            self.clock.now.return_value = datetime(2031, 1, 1, tzinfo=timezone.utc)
            operation(adapter)
            self.assertEqual(dop.dumps(doc),before)
            self.clock.now.return_value = datetime(2030, 2, 3, 4, 5, 6, tzinfo=timezone.utc)

    def test_transfer_deletion_and_virtual_copy_isolation(self):
        target = dop_document(self.dp,'Horse.CR2')
        item(target)['IPTC']['statusTitle'] = 'Delete me'
        target['Sidecar']['Source']['Items'].entries.append(dop.Entry(None,deepcopy(item(target))))
        before = dop.dumps(target)
        untouched = deepcopy(item(target))
        result = transfer_documents(xmp.loads(),target,self.xp,self.dp,delete_missing=True,item_index=1)
        self.assertEqual(item(result.document),untouched)
        self.assertEqual(item(result.document,1)['ModificationDate'],STAMP)
        self.assertEqual(result.document['Sidecar']['Date'],STAMP)
        self.assertEqual(dop.dumps(target),before)
        excluded = transfer_documents(xmp.loads(),target,self.xp,self.dp,delete_missing=True,exclude='*')
        self.assertEqual(dop.dumps(excluded.document),before)

    def test_files_dry_run_failure_cli_and_noop(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/'Horse.CR2.dop'
            dop.dump(dop_document(self.dp,'Horse.CR2'),path)
            before,mtime = path.read_bytes(),path.stat().st_mtime_ns
            preview = set_file(path,self.dp,{'photo.orientation':8},dry_run=True)
            self.assertEqual(item(preview.document)['ModificationDate'],STAMP)
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(path.stat().st_mtime_ns,mtime)
            with self.assertRaises(PropertyError):
                set_file(path,self.dp,{'iptc.title':'valid first','photo.orientation':99})
            self.assertEqual(path.read_bytes(),before)
            with redirect_stdout(StringIO()):
                self.assertEqual(main(['set',str(path),'--set','photo.orientation=8']),0)
            self.assertEqual(item(dop.load(path))['ModificationDate'],STAMP)
            before,mtime = path.read_bytes(),path.stat().st_mtime_ns
            self.clock.now.return_value = datetime(2031,1,1,tzinfo=timezone.utc)
            result = set_file(path,self.dp,{'photo.orientation':8})
            self.assertFalse(result.written)
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(path.stat().st_mtime_ns,mtime)

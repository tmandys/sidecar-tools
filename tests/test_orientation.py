"""TIFF orientations and the shared application adapter contract."""
from copy import deepcopy
import unittest

from sidecar_tools import dop, xmp
from sidecar_tools.adapters import SidecarAdapter, PhotoLab10, Lightroom6
from sidecar_tools.metadata import Metadata
from sidecar_tools.mappings import get_profile, apply_override
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_documents, TransferError


class OrientationTests(unittest.TestCase):
    def setUp(self):
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')

    def test_shared_contract_all_orientations_and_metadata(self):
        with self.assertRaises(TypeError):
            SidecarAdapter()
        for adapter in (PhotoLab10(dop_document(self.dp, 'Scan.tif')), Lightroom6(xmp.loads())):
            self.assertIsInstance(adapter, SidecarAdapter)
            self.assertIsNone(adapter.read_orientation())
            adapter.write_metadata(Metadata(3, 'Custom label'))
            adapter.write_invert(True, item_index=0)
            adapter.write_bw(True, item_index=0)
            for value in range(1, 9):
                adapter.write_orientation(value, item_index=0)
                self.assertEqual(adapter.read_orientation(), value)
                self.assertEqual(adapter.read_metadata(), Metadata(3, 'Custom label'))
            for invalid in (0, 9, True, 1.5, '8', None):
                with self.assertRaises(ValueError):
                    adapter.write_orientation(invalid)
                self.assertEqual(adapter.read_orientation(), 8)
            for index in (-1, 1, True):
                with self.assertRaises(IndexError):
                    adapter.write_orientation(1, item_index=index)

    def test_bidirectional_transfer_all_values_noop_and_deletion(self):
        for value in range(1, 9):
            document = dop_document(self.dp, 'Scan.tif', orientation=value)
            packet = xmp.loads()
            packet.set_property('urn:custom', 'Keep', 'unchanged')
            result = transfer_documents(document, packet, self.dp, self.xp)
            self.assertEqual(Lightroom6(result.document).read_orientation(), value)
            self.assertEqual(result.document.get_property('urn:custom', 'Keep'), 'unchanged')
            restored = transfer_documents(result.document, dop_document(self.dp, 'Scan.tif'), self.xp, self.dp)
            self.assertEqual(PhotoLab10(restored.document).read_orientation(), value)
            self.assertEqual(transfer_documents(document, result.document, self.dp, self.xp).changes, [])
            self.assertIsNone(Lightroom6(packet).read_orientation())
        empty = dop_document(self.dp, 'Scan.tif')
        preserved = transfer_documents(empty, result.document, self.dp, self.xp)
        self.assertEqual(Lightroom6(preserved.document).read_orientation(), 8)
        cleared = transfer_documents(empty, result.document, self.dp, self.xp, delete_missing=True)
        self.assertIsNone(Lightroom6(cleared.document).read_orientation())
        cleared_dop = transfer_documents(packet, document, self.xp, self.dp, delete_missing=True)
        self.assertIsNone(PhotoLab10(cleared_dop.document).read_orientation())

    def test_virtual_copy_isolation(self):
        document = dop_document(self.dp, 'Scan.tif', orientation=1)
        items = document['Sidecar']['Source']['Items']
        items.entries.append(dop.Entry(None, deepcopy(items.sequence()[0])))
        adapter = PhotoLab10(document)
        adapter.write_orientation(7, item_index=1)
        self.assertEqual(adapter.read_orientation(), 1)
        self.assertEqual(adapter.read_orientation(item_index=1), 7)
        result = transfer_documents(document, xmp.loads(), self.dp, self.xp, item_index=1)
        self.assertEqual(Lightroom6(result.document).read_orientation(), 7)

    def test_invalid_source_aborts_and_override_can_disable_mapping(self):
        document = dop_document(self.dp, 'Scan.tif', orientation=8)
        packet = xmp.loads()
        packet.set_property(xmp.TIFF, 'Orientation', '9')
        before = dop.dumps(document)
        with self.assertRaises(TransferError):
            transfer_documents(packet, document, self.xp, self.dp)
        self.assertEqual(dop.dumps(document), before)
        with self.assertRaises(ValueError):
            Lightroom6(packet).read_orientation()
        disabled = apply_override(self.xp, {
            'schema_version': 1, 'profile': self.xp.id,
            'fields': {'photo.orientation': {'enabled': False}},
        })
        result = transfer_documents(packet, document, disabled, self.dp, delete_missing=True)
        self.assertEqual(PhotoLab10(result.document).read_orientation(), 8)
        document['Sidecar']['Source']['Items'].sequence()[0]['Orientation'] = True
        with self.assertRaises(TransferError):
            transfer_documents(document, xmp.loads(), self.dp, self.xp)

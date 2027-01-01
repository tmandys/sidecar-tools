"""Sidecar metadata edits update MetadataDate, not image creation/modification."""
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
import xml.etree.ElementTree as ET

from sidecar_tools import xmp
from sidecar_tools.adapters import Lightroom6
from sidecar_tools.metadata import Metadata
from sidecar_tools.mappings import get_profile
from sidecar_tools.properties import set_file, PropertyError
from sidecar_tools.transfer import transfer_documents
from sidecar_tools.__main__ import main

STAMP = '2030-02-03T04:05:06Z'
CREATED = '2021-10-13T16:47:24.54'
MODIFIED = '2021-10-13T16:47:24.54'
OLD_METADATA = '2021-10-18T00:03:12+02:00'


def packet(attributes=True):
    values = {'CreateDate': CREATED, 'ModifyDate': MODIFIED, 'MetadataDate': OLD_METADATA}
    attrs = ' '.join(f'xmp:{key}="{value}"' for key, value in values.items()) if attributes else ''
    body = '' if attributes else ''.join(f'<xmp:{key}>{value}</xmp:{key}>' for key, value in values.items())
    return xmp.loads(f'<x:xmpmeta xmlns:x="{xmp.XMP_META}"><rdf:RDF xmlns:rdf="{xmp.RDF}" '
                     f'xmlns:xmp="{xmp.XMP_NS}"><rdf:Description {attrs}>{body}</rdf:Description></rdf:RDF></x:xmpmeta>')


class XmpTimestampTests(unittest.TestCase):
    def setUp(self):
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')
        clock = patch('sidecar_tools._xmp_changes.datetime')
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.clock.now.return_value = datetime(2030, 2, 3, 4, 5, 6, tzinfo=timezone.utc)

    def assert_dates(self, value):
        self.assertEqual(value.get_property(xmp.XMP_NS, 'CreateDate'), CREATED)
        self.assertEqual(value.get_property(xmp.XMP_NS, 'ModifyDate'), MODIFIED)
        self.assertEqual(value.get_property(xmp.XMP_NS, 'MetadataDate'), STAMP)
        tag = '{' + xmp.XMP_NS + '}MetadataDate'
        root = ET.fromstring(xmp.dumps(value))
        self.assertEqual(sum(int(tag in node.attrib) + int(node.tag == tag) for node in root.iter()), 1)

    def test_adapter_and_generic_writes_attributes_elements_and_noop(self):
        operations = [lambda a: a.set_prop('iptc.title','Title'),
                      lambda a: a.write_metadata(Metadata(3,'Green')),
                      lambda a: a.write_orientation(8),
                      lambda a: a.write_invert(True), lambda a: a.write_bw(True)]
        for attributes in (True, False):
            for operation in operations:
                p = packet(attributes)
                operation(Lightroom6(p))
                self.assert_dates(p)
                before = xmp.dumps(p)
                self.clock.now.return_value = datetime(2031, 1, 1, tzinfo=timezone.utc)
                operation(Lightroom6(p))
                self.assertEqual(xmp.dumps(p), before)
                self.clock.now.return_value = datetime(2030, 2, 3, 4, 5, 6, tzinfo=timezone.utc)

    def test_deletion_transfer_and_filters_preserve_source(self):
        source = packet()
        source.set_localized_text(xmp.DC, 'title', '', 'x-default', 'Title')
        target = packet(False)
        before = xmp.dumps(source)
        result = transfer_documents(source,target,self.xp,self.xp,include='iptc.title')
        self.assert_dates(result.document)
        self.assertEqual(xmp.dumps(source),before)
        result = transfer_documents(xmp.loads(),result.document,self.xp,self.xp,delete_missing=True)
        self.assert_dates(result.document)
        self.assertIsNone(Lightroom6(result.document).get_prop('iptc.title'))
        excluded = transfer_documents(source,target,self.xp,self.xp,exclude='*')
        self.assertEqual(xmp.dumps(excluded.document),xmp.dumps(target))

    def test_new_packet_helper_and_low_level_primitives(self):
        p = xmp.loads()
        xmp.write_metadata(p,Metadata(1,'Red'))
        self.assertEqual(p.get_property(xmp.XMP_NS,'MetadataDate'),STAMP)
        self.assertFalse(p.does_property_exist(xmp.XMP_NS,'CreateDate'))
        self.assertFalse(p.does_property_exist(xmp.XMP_NS,'ModifyDate'))
        before = xmp.dumps(p)
        self.clock.now.return_value = datetime(2031,1,1,tzinfo=timezone.utc)
        xmp.write_metadata(p,Metadata(1,'Red'))
        self.assertEqual(xmp.dumps(p),before)
        raw = packet()
        raw.set_property(xmp.XMP_NS,'Label','Green')
        self.assertEqual(raw.get_property(xmp.XMP_NS,'MetadataDate'),OLD_METADATA)

    def test_legacy_xap_prefix_and_multiple_descriptions(self):
        # Representative structure from the user's XMP Toolkit 3.0 sidecar.
        p = xmp.loads('''<x:xmpmeta xmlns:x="adobe:ns:meta/"
            x:xmptk="XMP toolkit 3.0-28, framework 1.6">
          <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
            <rdf:Description rdf:about=""
                xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/">
              <crs:Version>3.1</crs:Version>
              <crs:HasSettings>False</crs:HasSettings>
              <crs:CropTop>0.180542</crs:CropTop>
              <crs:HasCrop>True</crs:HasCrop>
            </rdf:Description>
            <rdf:Description rdf:about="" xmlns:exif="http://ns.adobe.com/exif/1.0/">
              <exif:DateTimeOriginal>2009-12-30T10:09:37+01:00</exif:DateTimeOriginal>
              <exif:Flash rdf:parseType="Resource"><exif:Fired>False</exif:Fired></exif:Flash>
            </rdf:Description>
            <rdf:Description rdf:about="" xmlns:pdf="http://ns.adobe.com/pdf/1.3/"/>
            <rdf:Description rdf:about="" xmlns:xap="http://ns.adobe.com/xap/1.0/">
              <xap:Rating>0</xap:Rating>
            </rdf:Description>
          </rdf:RDF>
        </x:xmpmeta>''')
        before = ET.fromstring(xmp.dumps(p))
        adapter = Lightroom6(p)
        adapter.set_prop('iptc.imageRating', 0)
        self.assertFalse(p.does_property_exist(xmp.XMP_NS, 'MetadataDate'))
        adapter.set_prop('iptc.imageRating', 3)
        self.assertEqual(p.get_property(xmp.XMP_NS, 'MetadataDate'), STAMP)
        self.assertFalse(p.does_property_exist(xmp.XMP_NS, 'ModifyDate'))
        self.assertFalse(p.does_property_exist(xmp.XMP_NS, 'CreateDate'))
        after = ET.fromstring(xmp.dumps(p))
        # Compare the entire remaining XML tree, including unknown structures.
        def contents(node):
            return (node.tag, node.attrib, (node.text or '').strip(),
                    [contents(c) for c in node
                     if c.tag not in {'{' + xmp.XMP_NS + '}Rating',
                                      '{' + xmp.XMP_NS + '}MetadataDate'}])
        self.assertEqual(contents(before), contents(after))
        self.assertEqual(adapter.get_prop('iptc.imageRating'), 3)

    def test_file_dryrun_failure_noop_and_cli(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/'Horse.xmp'
            xmp.dump(packet(),path)
            before,mtime = path.read_bytes(),path.stat().st_mtime_ns
            preview = set_file(path,self.xp,{'iptc.title':'Title'},dry_run=True)
            self.assert_dates(preview.document)
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(path.stat().st_mtime_ns,mtime)
            with self.assertRaises(PropertyError):
                set_file(path,self.xp,{'iptc.title':'Title','photo.orientation':99})
            self.assertEqual(path.read_bytes(),before)
            with redirect_stdout(StringIO()):
                self.assertEqual(main(['set',str(path),'--set','iptc.title="Title"']),0)
            self.assert_dates(xmp.load(path))
            before,mtime = path.read_bytes(),path.stat().st_mtime_ns
            self.clock.now.return_value = datetime(2031,1,1,tzinfo=timezone.utc)
            self.assertFalse(set_file(path,self.xp,{'iptc.title':'Title'}).written)
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(path.stat().st_mtime_ns,mtime)

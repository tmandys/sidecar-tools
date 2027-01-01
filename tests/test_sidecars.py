"""Profile-driven construction, time semantics and caller-owned output planning."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
import xml.etree.ElementTree as ET

from sidecar_tools import Sidecar, create_sidecar, serialize_sidecar, sidecar_path, dop, xmp
from sidecar_tools.mappings import get_profile, apply_override, MappingProfileError
from sidecar_tools.properties import PropertyAccess, PropertyError, UnsupportedPropertyError

SCAN = datetime(2026, 12, 31, 23, 45, 12, 123456, timezone(timedelta(hours=5, minutes=30)))
CREATED = datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc)


def item(document):
    return document['Sidecar']['Source']['Items'].sequence()[0]


class SidecarCreationTests(unittest.TestCase):
    def create(self, profile, **kwargs):
        with patch('sidecar_tools.sidecars._now', return_value=CREATED):
            return create_sidecar(profile, image_name=kwargs.pop('image_name', 'Photo.CR3'),
                                  scanned_at=kwargs.pop('scanned_at', SCAN), **kwargs)

    def test_names_escaping_properties_and_time_semantics(self):
        name = 'Žluťoučký kůň & "scan" <1>\'.CR3'
        values = {'iptc.title': 'Kůň & snímek', 'photo.orientation': 8,
                  'development.invert': True, 'development.bw': True, 'iptc.imageRating': 4}
        original = deepcopy(values)
        for profile in ('photolab-10.4', 'lightroom-6.14'):
            with self.subTest(profile=profile):
                result = self.create(profile, image_name=name, properties=values)
                self.assertIsInstance(result, Sidecar)
                self.assertEqual((result.scanned_at, result.created_at), (SCAN, CREATED))
                text = serialize_sidecar(result)
                self.assertEqual(serialize_sidecar(result), text)
                parsed = dop.loads(text) if result.profile.format == 'dop' else xmp.loads(text)
                access = PropertyAccess(parsed, result.profile)
                for field, value in values.items():
                    self.assertEqual(access.get_prop(field), value)
                if result.profile.format == 'dop':
                    value = item(parsed)
                    self.assertEqual(value['Name'], name)
                    self.assertEqual(value['ShotDate'], SCAN.isoformat())
                    self.assertEqual(value['CreationDate'], '2027-01-01T10:00:00Z')
                    self.assertEqual(value['ModificationDate'], value['CreationDate'])
                    self.assertEqual(parsed['Sidecar']['Date'], value['CreationDate'])
                    self.assertEqual(value['Settings']['Version'], '21.3')
                    self.assertNotEqual(value['Uuid'], parsed['Sidecar']['Source']['Uuid'])
                else:
                    root = ET.fromstring(text)
                    subject = root.find('.//{' + xmp.RDF + '}Description')
                    self.assertEqual(subject.get('{' + xmp.RDF + '}about'), name)
                    self.assertEqual(parsed.get_property(xmp.XMP_NS, 'CreateDate'), SCAN.isoformat())
                    self.assertEqual(parsed.get_property(xmp.XMP_NS, 'MetadataDate'), '2027-01-01T10:00:00Z')
                    for ns, key in [(xmp.EXIF, 'DateTimeOriginal'), (xmp.PHOTOSHOP, 'DateCreated'),
                                    (xmp.XMP_NS, 'ModifyDate')]:
                        self.assertFalse(parsed.does_property_exist(ns, key))
        self.assertEqual(values, original)

    def test_time_zones_and_empty_properties(self):
        for offset in (timezone.utc, timezone(timedelta(hours=-3, minutes=-30))):
            scan = SCAN.astimezone(offset)
            for profile in ('photolab-10.4', 'lightroom-6.14', 'lightcraft-0.14'):
                result = self.create(profile, scanned_at=scan)
                stored = (item(result.document)['ShotDate'] if result.profile.format == 'dop'
                          else result.document.get_property(xmp.XMP_NS, 'CreateDate'))
                self.assertEqual(datetime.fromisoformat(stored.replace('Z', '+00:00')), SCAN)
                self.assertEqual(datetime.fromisoformat(stored.replace('Z', '+00:00')).utcoffset(), scan.utcoffset())

    def test_historical_date_is_explicit_and_never_replaced_by_scan(self):
        profile = get_profile('lightroom-6.14')
        with self.assertRaises(UnsupportedPropertyError):
            self.create(profile, properties={'iptc.dateCreated': '1954-05-01'})
        props = [p.to_dict() for p in profile.field('iptc.dateCreated').properties]
        props[0]['value_type'] = 'text'
        override = apply_override(profile, {'schema_version': 1, 'profile': profile.id,
            'fields': {'iptc.dateCreated': {'properties': props, 'codec': 'text', 'status': 'implemented'}}})
        result = self.create(override, properties={'iptc.dateCreated': '1954-05-01'})
        self.assertEqual(result.document.get_property(xmp.PHOTOSHOP, 'DateCreated'), '1954-05-01')
        self.assertEqual(result.document.get_property(xmp.XMP_NS, 'CreateDate'), SCAN.isoformat())

    def test_paths_collisions_and_no_sidecar_writes(self):
        with TemporaryDirectory() as directory:
            raw = Path(directory) / 'Kůň.final.CR3'
            xmp_path = sidecar_path(raw, 'lightroom-6.14')
            self.assertEqual(xmp_path.name, 'Kůň.final.xmp')
            self.assertEqual(sidecar_path(raw, 'photolab-10.4').name, 'Kůň.final.CR3.dop')
            self.assertEqual(sidecar_path(raw, 'lightcraft-0.14'), xmp_path)
            self.assertFalse(raw.exists())
            xmp_path.write_bytes(b'Existing content must not change')
            for profile in ('photolab-10.4', 'lightroom-6.14', 'lightcraft-0.14'):
                serialize_sidecar(self.create(profile, image_name=raw.name))
            self.assertEqual(list(Path(directory).iterdir()), [xmp_path])
            self.assertEqual(xmp_path.read_bytes(), b'Existing content must not change')

    def test_invalid_inputs_and_unsupported_values_are_explicit(self):
        for name in ('', '.', '..', '../A.CR3', 'a/b.CR3', 'a\\b.CR3', 'A:scan.CR3',
                     'Photo', 'Photo.xmp', 'Photo.dop', 'A\x00.CR3', 'A\ud800.CR3', 'A\uffff.CR3'):
            with self.subTest(name=repr(name)), self.assertRaises(ValueError):
                self.create('lightroom-6.14', image_name=name)
        for scan in (None, '2027-01-01T12:00:00Z', datetime(2027, 1, 1),
                     datetime(2027, 1, 1, tzinfo=timezone(timedelta(seconds=30)))):
            with self.subTest(scan=scan), self.assertRaises((ValueError, TypeError)):
                self.create('photolab-10.4', scanned_at=scan)
        for values in ({'photo.orientation': 9}, {'iptc.title': ['one', 'two']},
                       {'iptc.title': {'en': 'Title'}}, {'development.bw': 'true'}):
            original = deepcopy(values)
            with self.assertRaises(PropertyError):
                self.create('lightroom-6.14', properties=values)
            self.assertEqual(values, original)
        with self.assertRaises(UnsupportedPropertyError):
            self.create('lightcraft-0.14', properties={'development.invert': True})
        with self.assertRaises(MappingProfileError):
            self.create('lightroom-6.14', properties={'unknown.field': True})
        with self.assertRaises(TypeError):
            self.create('lightroom-6.14', properties=[])
        with self.assertRaises(MappingProfileError):
            self.create('unknown-profile')
        with self.assertRaises(ValueError):
            self.create(replace(get_profile('photolab-10.4'), versions=('11.0',)))
        with self.assertRaises(TypeError):
            serialize_sidecar(xmp.loads())
        with self.assertRaises(TypeError):
            serialize_sidecar(replace(self.create('photolab-10.4'), document=xmp.loads()))

    def test_overrides_cannot_silently_replace_constructor_fields(self):
        profile = get_profile('photolab-10.4')
        props = [p.to_dict() for p in profile.field('iptc.title').properties]
        for name in ('ShotDate', 'Name', 'CreationDate'):
            props[0]['path'] = ['Sidecar', 'Source', 'Items', '*', name]
            overridden = apply_override(profile, {'schema_version': 1, 'profile': profile.id,
                'fields': {'iptc.title': {'properties': props}}})
            with self.assertRaisesRegex(PropertyError, 'reserved'):
                self.create(overridden, properties={'iptc.title': 'Do not silently discard me'})
        profile = get_profile('lightroom-6.14')
        for field in ('xmp.xmp.CreateDate', 'xmp.xmp.MetadataDate'):
            props = [p.to_dict() for p in profile.field(field).properties]
            props[0]['value_type'] = 'text'
            overridden = apply_override(profile, {'schema_version': 1, 'profile': profile.id,
                'fields': {field: {'properties': props, 'codec': 'text', 'status': 'implemented'}}})
            with self.assertRaisesRegex(PropertyError, 'reserved'):
                self.create(overridden, properties={field: '1954-05-01'})

    def test_lightcraft_selection(self):
        result = self.create('lightcraft-0.14', properties={'photo.selection': 'pick'})
        self.assertEqual(result.document.get_property(xmp.LIGHTCRAFT, 'flag'), 'pick')

"""GPS numeric fidelity, compound altitude fields and CLI serialization."""
from decimal import Decimal
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from sidecar_tools import dop, xmp, gps
from sidecar_tools.adapters import PhotoLab10, Lightroom6
from sidecar_tools.mappings import get_profile, apply_override
from sidecar_tools.properties import (ID_GPS_LATITUDE as LAT, ID_GPS_LONGITUDE as LON,
    ID_GPS_ALTITUDE as ALT, PropertyError, PropertyReadError, set_properties)
from sidecar_test_support import dop_document
from sidecar_tools.transfer import transfer_documents
from sidecar_tools.__main__ import main


class GpsTests(unittest.TestCase):
    def setUp(self):
        self.dp, self.xp = get_profile('photolab-10.4'), get_profile('lightroom-6.14')

    def test_roundtrip_all_hemispheres_boundaries_and_negative_altitude(self):
        for lat, lon, alt in [('49.31666669444445', '14.233333305555556', '499'),
                              ('-33.1234567890123456789', '-70.125', '-430.125'),
                              ('90', '180', '0'), ('-90', '-180', '12.345'), ('0', '0', '100')]:
            values = dict(zip((LAT,LON,ALT), map(Decimal,(lat,lon,alt))))
            document = dop_document(self.dp,'Horse.CR2',properties=values)
            packet = transfer_documents(document,xmp.loads(),self.dp,self.xp).document
            copied = transfer_documents(packet,dop_document(self.dp,'Horse.CR2'),self.xp,self.dp).document
            for key, value in values.items():
                self.assertEqual(Lightroom6(packet).get_prop(key),value)
                self.assertEqual(PhotoLab10(copied).get_prop(key),value)
            self.assertEqual(packet.get_property(xmp.EXIF,'GPSAltitudeRef'),'1' if Decimal(alt)<0 else '0')

    def test_real_lr_formats_and_default_altitude_reference(self):
        fixtures = Path(__file__).parent/'fixtures'
        for path in [fixtures/'lightroom/6/Horse.xmp',fixtures/'lightcraft/0.14/Horse.xmp']:
            result = transfer_documents(xmp.load(path),dop_document(self.dp,'Horse.CR2'),self.xp,self.dp,
                                        include='photo.gps*')
            adapter = PhotoLab10(result.document)
            self.assertEqual(adapter.get_prop(ALT),Decimal(499))
            self.assertLess(abs(adapter.get_prop(LAT)-Decimal('49.31666669444445')),Decimal('0.00000001'))
            self.assertLess(abs(adapter.get_prop(LON)-Decimal('14.233333305555556')),Decimal('0.00000001'))
            if path.parent.name=='6':
                self.assertTrue(any('EXIF default 0' in w for w in result.warnings))

    def test_missing_preserve_delete_compound_and_filter(self):
        packet=set_properties(xmp.loads(),self.xp,{LAT:0,LON:0,ALT:-12}).document
        packet.set_property(xmp.EXIF,'GPSImgDirection','123/1')
        empty=dop_document(self.dp,'Horse.CR2')
        result=transfer_documents(empty,packet,self.dp,self.xp)
        self.assertEqual(Lightroom6(result.document).get_prop(ALT),-12)
        result=transfer_documents(empty,packet,self.dp,self.xp,delete_missing=True,exclude='photo.gpsAltitude')
        self.assertEqual(Lightroom6(result.document).get_prop(ALT),-12)
        self.assertIsNone(Lightroom6(result.document).get_prop(LAT))
        result=transfer_documents(empty,packet,self.dp,self.xp,delete_missing=True)
        self.assertFalse(result.document.does_property_exist(xmp.EXIF,'GPSAltitude'))
        self.assertFalse(result.document.does_property_exist(xmp.EXIF,'GPSAltitudeRef'))
        self.assertEqual(result.document.get_property(xmp.EXIF,'GPSImgDirection'),'123/1')

    def test_invalid_values_abort_without_modification(self):
        document=dop_document(self.dp,'Horse.CR2')
        adapter=PhotoLab10(document)
        for key,value in [(LAT,91),(LON,-181),(ALT,float('nan')),(ALT,True),(LAT,'49')]:
            before=dop.dumps(document)
            with self.assertRaises(PropertyError): adapter.set_prop(key,value)
            self.assertEqual(dop.dumps(document),before)
        for text in ['49,60N','91,0N','49,0E','49,1,60N','-49,1N','49,1.5,1N']:
            packet=xmp.loads()
            packet.set_property(xmp.EXIF,'GPSLatitude',text)
            with self.assertRaises(PropertyReadError): Lightroom6(packet).get_prop(LAT)
        for altitude,reference in [('1/0','0'),('1/1','2'),('-1/1','0'),(None,'0')]:
            packet=xmp.loads()
            if altitude is not None: packet.set_property(xmp.EXIF,'GPSAltitude',altitude)
            packet.set_property(xmp.EXIF,'GPSAltitudeRef',reference)
            with self.assertRaises(PropertyReadError): Lightroom6(packet).get_prop(ALT)

    def test_override_and_same_format_exact_decimal(self):
        props=[p.to_dict() for p in self.xp.field(ALT).properties]
        props[0]['path']=['exif:CustomAltitude']
        props[1]['path']=['exif:CustomAltitudeRef']
        profile=apply_override(self.xp,{'schema_version':1,'profile':self.xp.id,'fields':{ALT:{'properties':props}}})
        packet=set_properties(xmp.loads(),profile,{ALT:Decimal('-12.12345678901234567890123456789')}).document
        self.assertEqual(Lightroom6(packet,profile=profile).get_prop(ALT),Decimal('-12.12345678901234567890123456789'))
        source=dop_document(self.dp,'Horse.CR2',properties={LAT:Decimal('49.12345678901234567890123456789')})
        result=transfer_documents(source,dop_document(self.dp,'Other.CR2'),self.dp,self.dp)
        self.assertEqual(PhotoLab10(result.document).get_prop(LAT),PhotoLab10(source).get_prop(LAT))

    def test_cli_numeric_set_and_decimal_json(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'Horse.CR2.dop'
            with redirect_stdout(StringIO()):
                self.assertEqual(main(['set',str(path),'--create-missing','--set',f'{LAT}=49.1234567890123456789','--set',f'{ALT}=-12.5']),0)
            output=StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(['get',str(path),'--field',LAT,'--format','json']),0)
            self.assertEqual(json.loads(output.getvalue())['fields'][0]['value'],'49.1234567890123456789')

from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

from sidecar_tools.dop import load
from sidecar_tools.__main__ import main
from sidecar_tools.mappings import (MappingProfileError, apply_override, catalog_from_iptc, compare_profiles,
    get_catalog, get_profile, list_profiles, load_override, loads_catalog, loads_profile)

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
RDF = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'


class MappingTests(unittest.TestCase):
    def test_catalog_runtime_import_and_provenance(self):
        catalog = get_catalog()
        self.assertEqual(loads_catalog(json.dumps(catalog.to_dict())), catalog)
        field = catalog.field('iptc.countryCode')
        self.assertEqual(field.standard['path'], 'ipmd_top/countryCode')
        self.assertEqual(field.standard['iim_max_bytes'], 3)
        self.assertEqual(field.constraints['allowed_lengths'], [2,3])
        self.assertEqual(field.standard['description_kind'], 'helptext')
        self.assertIn('ISO 3166', field.description)
        self.assertEqual(field.standard['license'], 'CC-BY-4.0')
        # Minimal external TechReference must be read dynamically, not replaced
        # with bundled standard definitions or guessed from a version string.
        reference = {'ipmd_top': {'customField': {'name':'Custom field', 'datatype':'string',
                     'helptext':'External description', 'XMPid':'custom:Field'}}, 'ipmd_struct':{}}
        imported = catalog_from_iptc(json.dumps(reference), version='test', source_url='https://example.test/ref.json')
        self.assertEqual(imported.field('iptc.customField').description, 'External description')
        self.assertEqual(imported.field('iptc.customField').standard['version'], 'test')
        with self.assertRaises(MappingProfileError):
            imported.field('iptc.countryCode')

    def test_profiles_round_trip(self):
        for profile_id in list_profiles():
            profile = get_profile(profile_id)
            self.assertEqual(loads_profile(json.dumps(profile.to_dict())), profile)
        self.assertEqual(get_profile('photolab-10.4').format_versions, ('21.0',))
        self.assertEqual(get_profile('lightroom-6.14').versions, ('6.14',))

    def test_iptc_coverage_and_real_xmp_shapes(self):
        dop = get_profile('photolab-10.4')
        xmp = get_profile('lightroom-6.14')
        item = load(FIXTURES/'photolab/10.4/Test01.jpg.dop')['Sidecar']['Source']['Items'].sequence()[0]
        bindings = [f for f in dop.fields if 'IPTC' in f.properties[0].path]
        self.assertEqual({f.properties[0].path[-1] for f in bindings}, {e.key for e in item['IPTC'].entries})
        description = ET.parse(FIXTURES/'lightroom/6/Horse.xmp').find(RDF+'RDF/'+RDF+'Description')
        for binding in bindings:
            with self.subTest(field=binding.field_id):
                prop = xmp.field(binding.field_id).properties[0]
                node = description
                for component in prop.path[:-1]:
                    prefix,name=component.split(':')
                    node=node.find('{'+xmp.namespace(prefix)+'}'+name)
                    self.assertIsNotNone(node)
                prefix,name=prop.path[-1].split(':')
                tag='{'+xmp.namespace(prefix)+'}'+name
                if prop.value_type=='text':
                    self.assertIn(tag,node.attrib)
                else:
                    child=node.find(tag)
                    self.assertIsNotNone(child)
                    container={'lang-alt':'Alt','seq-text':'Seq','bag-text':'Bag'}[prop.value_type]
                    members=child.findall(RDF+container+'/'+RDF+'li')
                    self.assertEqual(len(members),1)
                    if prop.value_type=='lang-alt':
                        self.assertEqual(members[0].get('{http://www.w3.org/XML/1998/namespace}lang'),'x-default')

    def test_observed_lengths_are_not_application_limits(self):
        dop=get_profile('photolab-10.4').field('iptc.countryCode').properties[0]
        xmp=get_profile('lightroom-6.14').field('iptc.countryCode').properties[0]
        self.assertEqual(dop.observed_lengths,(3,))
        self.assertEqual(xmp.observed_lengths,(2,))
        self.assertIsNone(dop.constraints['max_length'])
        self.assertIsNone(xmp.constraints['max_length'])

    def test_generic_join_retains_unmapped_fields(self):
        forward=compare_profiles(get_profile('photolab-10.4'),get_profile('lightroom-6.14'))
        rows={row['field_id']:row for row in forward['fields']}
        self.assertEqual(rows['iptc.title']['state'],'mapped')
        self.assertEqual(rows['iptc.locationCreated']['state'],'target-only')
        self.assertEqual(rows['photo.hierarchicalKeywords']['state'],'target-only')
        self.assertEqual(rows['iptc.title']['source']['status'],'implemented')
        reverse=compare_profiles(get_profile('lightroom-6.14'),get_profile('photolab-10.4'))
        self.assertEqual(next(row for row in reverse['fields'] if row['field_id']=='iptc.locationCreated')['state'],'source-only')

    def test_override_precedence_disable_and_immutability(self):
        base=get_profile('lightroom-6.14')
        before=base.to_dict()
        prop=base.field('iptc.countryCode').properties[0].to_dict()
        prop['constraints']={'evidence':'user','max_length':2,'length_unit':'characters'}
        patch={'schema_version':1,'profile':base.id,'fields':{'iptc.countryCode':{'properties':[prop]}}}
        updated=apply_override(base,patch,origin='project.json')
        self.assertEqual(updated.field('iptc.countryCode').properties[0].constraints['max_length'],2)
        disabled=apply_override(updated,{'schema_version':1,'profile':base.id,'fields':{'iptc.countryCode':{'enabled':False}}},origin='user.json')
        self.assertEqual(disabled.applied_overrides,('project.json','user.json'))
        self.assertFalse(disabled.field('iptc.countryCode').enabled)
        self.assertEqual(base.to_dict(),before)
        self.assertEqual(patch['fields']['iptc.countryCode']['properties'][0]['constraints']['max_length'],2)
        result=compare_profiles(get_profile('photolab-10.4'),disabled)
        self.assertEqual(next(row for row in result['fields'] if row['field_id']=='iptc.countryCode')['state'],'disabled')

    def test_invalid_profiles_and_overrides(self):
        base=get_profile('lightroom-6.14')
        for change in ('schema','duplicate','namespace','target','unknown-field','negative-length','length-unit'):
            data=base.to_dict()
            if change=='schema': data['schema_version']=2
            elif change=='duplicate': data['fields'].append(deepcopy(data['fields'][0]))
            elif change=='namespace': data['fields'][0]['properties'][0]['path']=['missing:Field']
            elif change=='target': data['fields'][1]['properties']=deepcopy(data['fields'][0]['properties'])
            elif change=='unknown-field': data['fields'][0]['field_id']='iptc.typo'
            elif change=='negative-length': data['fields'][0]['properties'][0]['constraints']['max_length']=-1
            else: data['fields'][0]['properties'][0]['constraints']['length_unit']='ambiguous'
            with self.subTest(change=change),self.assertRaises(MappingProfileError):
                loads_profile(json.dumps(data))
        for patch in (
            {'schema_version':1,'profile':'wrong','fields':{}},
            {'schema_version':1,'profile':base.id,'fields':{'iptc.typo':{'enabled':False}}},
            {'schema_version':1,'profile':base.id,'fields':{'iptc.title':{'enable':False}}},
        ):
            with self.assertRaises(MappingProfileError): apply_override(base,patch)
        with self.assertRaises(MappingProfileError): loads_catalog('{"schema_version":1,"id":"a","id":"b"}')
        with self.assertRaises(MappingProfileError): get_profile('photolab-11')

    def test_cli_profiles_catalog_compare_and_override(self):
        def output(args):
            stream=io.StringIO()
            with redirect_stdout(stream): self.assertEqual(main(args),0)
            return stream.getvalue()
        self.assertEqual(json.loads(output(['mappings','list','--format','json'])),list(list_profiles()))
        self.assertIn('iptc.countryCode',output(['fields']))
        self.assertEqual(json.loads(output(['fields','--field','iptc.countryCode','--format','json']))['fields'][0]['standard']['iim_max_bytes'],3)
        self.assertIn('implemented',output(['mappings','show','photolab-10.4']))
        self.assertIn('target-only',output(['mappings','compare','photolab-10.4','lightroom-6.14']))
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'override.json'
            path.write_text(json.dumps({'schema_version':1,'profile':'lightroom-6.14','fields':{'iptc.title':{'enabled':False}}}))
            data=json.loads(output(['mappings','show','lightroom-6.14','--override',str(path),'--format','json']))
            self.assertFalse(next(f for f in data['fields'] if f['field_id']=='iptc.title')['enabled'])
            self.assertEqual(data['applied_overrides'],[str(path)])
        for args in (['mappings','show'],['mappings','show','missing'],['fields','--field','typo']):
            with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit) as exc: main(args)
            self.assertEqual(exc.exception.code,2)

    def test_module_entry_point(self):
        result=subprocess.run([sys.executable,'-m','sidecar_tools','mappings','list','--format','json'],check=True,capture_output=True,text=True)
        self.assertEqual(json.loads(result.stdout),list(list_profiles()))


if __name__=='__main__':
    unittest.main()

"""Recreate every metadata property in the Lightroom fixtures via public APIs.

ElementTree supplies an independent, deliberately strict fixture reader. The
writer starts with an empty packet: no fixture XML is passed to the XMP parser
or copied into its DOM. Compare values, namespaces, array kinds and sequence
order, allowing the equivalent attribute/element RDF structure encodings.
"""
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

from sidecar_tools import xmp


FIXTURES = Path(__file__).parent / "fixtures" / "lightroom" / "6"
RDF = "{" + xmp.RDF + "}"
LANG = "{" + xmp.XML + "}lang"


def fields(node):
    result = {}
    for key, text in node.attrib.items():
        if key in (RDF + "about", RDF + "parseType"):
            continue
        if key.startswith(RDF) or key == LANG:
            raise AssertionError(f"Unsupported structure attribute: {key}")
        result[key] = ("literal", text)
    for child in node:
        if child.tag in result or child.tag.startswith(RDF):
            raise AssertionError(f"Duplicate or unsupported property: {child.tag}")
        result[child.tag] = value(child)
    return tuple(sorted(result.items()))


def value(node):
    if len(node) == 1 and node[0].tag in (RDF + "Bag", RDF + "Seq", RDF + "Alt"):
        if node.attrib:
            raise AssertionError("Unexpected array qualifiers")
        container = node[0]
        kind = container.tag.removeprefix(RDF)
        if container.attrib or any(item.tag != RDF + "li" for item in container):
            raise AssertionError("Unsupported array representation")
        if kind == "Alt":
            items = []
            for item in container:
                if len(item) or set(item.attrib) != {LANG}:
                    raise AssertionError("Expected a language alternative")
                items.append((item.attrib[LANG], item.text or ""))
        else:
            items = [value(item) for item in container]
        return kind, tuple(items if kind == "Seq" else sorted(items))
    if len(node) == 1 and node[0].tag == RDF + "Description":
        if node.attrib:
            raise AssertionError("Unexpected structure qualifiers")
        return "struct", fields(node[0])
    if node.attrib or len(node):
        if node.text and node.text.strip():
            raise AssertionError("Unexpected mixed content")
        return "struct", fields(node)
    return "literal", node.text or ""


def metadata(text):
    root = ET.fromstring(text)
    rdf = root.find(RDF + "RDF")
    if rdf is None or len(rdf) != 1 or rdf[0].tag != RDF + "Description":
        raise AssertionError("Expected one metadata subject")
    return rdf[0].get(RDF + "about", ""), fields(rdf[0])


def write_fields(packet, properties, namespace=None, parent=""):
    for expanded, data in properties:
        uri, name = expanded[1:].split("}", 1)
        if parent:
            prefix = packet.register_namespace(uri, next(
                prefix for prefix, known_uri in xmp.NAMESPACES.items() if known_uri == uri
            ))
            path = parent + "/" + prefix + name
        else:
            path = name
        write_value(packet, namespace or uri, path, data)


def write_value(packet, namespace, path, data):
    kind, content = data
    if kind == "literal":
        packet.set_property(namespace, path, content)
    elif kind == "struct":
        write_fields(packet, content, namespace, path)
    elif kind == "Alt":
        for language, text in content:
            packet.set_localized_text(namespace, path, "", language, text)
    elif kind in ("Bag", "Seq"):
        options = {"prop_array_is_ordered": kind == "Seq"}
        for item_kind, item_content in content:
            if item_kind == "literal":
                packet.append_array_item(namespace, path, item_content, options)
            elif item_kind == "struct":
                index = packet.append_array_struct_item(namespace, path, options)
                write_fields(packet, item_content, namespace, f"{path}[{index}]")
            else:
                raise AssertionError(f"Unsupported array member: {item_kind}")
    else:
        raise AssertionError(f"Unsupported value: {kind}")


class LightroomCreationTests(unittest.TestCase):
    def test_create_complete_lightroom_fixtures_from_empty_packet(self):
        fixtures = sorted(FIXTURES.glob("*.xmp"))
        self.assertTrue(fixtures, "The Lightroom reference fixtures must exist")
        for fixture in fixtures:
            with self.subTest(fixture=fixture.name), TemporaryDirectory() as directory:
                reference = fixture.read_text(encoding="utf-8-sig")
                subject, expected = metadata(reference)
                self.assertEqual(subject, "")
                packet = xmp.loads()
                write_fields(packet, expected)
                target = Path(directory) / fixture.name
                xmp.dump(packet, target)
                actual = target.read_text(encoding="utf-8")
                self.assertEqual(metadata(actual), (subject, expected))
                self.assertEqual(metadata(xmp.dumps(xmp.load(target))), (subject, expected))
                # All namespaces used in the fixture retain conventional prefixes.
                declarations = dict(item for _, item in ET.iterparse(
                    StringIO(actual), events=("start-ns",)
                ))
                for _, (prefix, uri) in ET.iterparse(StringIO(reference), events=("start-ns",)):
                    self.assertEqual(declarations.get(prefix), uri)

    def test_comparison_detects_values_array_kinds_order_and_languages(self):
        def read(body):
            return metadata(f'<x:xmpmeta xmlns:x="{xmp.XMP_META}"><rdf:RDF '
                            f'xmlns:rdf="{xmp.RDF}" xmlns:dc="{xmp.DC}">'
                            f'<rdf:Description>{body}</rdf:Description></rdf:RDF></x:xmpmeta>')

        seq = '<dc:creator><rdf:Seq><rdf:li>A</rdf:li><rdf:li>B</rdf:li></rdf:Seq></dc:creator>'
        self.assertNotEqual(read(seq), read(seq.replace('>A<', '>changed<')))
        self.assertNotEqual(read(seq), read(seq.replace('Seq', 'Bag')))
        reversed_seq = seq.replace('<rdf:li>A</rdf:li><rdf:li>B</rdf:li>',
                                   '<rdf:li>B</rdf:li><rdf:li>A</rdf:li>')
        self.assertNotEqual(read(seq), read(reversed_seq))
        alt = '<dc:title><rdf:Alt><rdf:li xml:lang="cs">Title</rdf:li></rdf:Alt></dc:title>'
        self.assertNotEqual(read(alt), read(alt.replace('"cs"', '"en"')))


if __name__ == "__main__":
    unittest.main()

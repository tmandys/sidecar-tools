"""XML-backed test double for the subset of XMPMeta used by transfer tests.

This is not shipped or used as a production XMP backend. Production integration tests exercise the standard-library XML implementation.
"""
from copy import deepcopy
from io import StringIO
import re
import xml.etree.ElementTree as ET

RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
LANG = "{http://www.w3.org/XML/1998/namespace}lang"


class Packet:
    def __init__(self, source="", **kwargs):
        source = source or '<x:xmpmeta xmlns:x="adobe:ns:meta/" xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:RDF><rdf:Description rdf:about=""/></rdf:RDF></x:xmpmeta>'
        self.namespaces = dict(value for _, value in ET.iterparse(StringIO(source), events=["start-ns"]))
        self.root = ET.fromstring(source)

    def clone(self):
        return deepcopy(self)

    def serialize_to_str(self):
        for prefix, uri in self.namespaces.items():
            if not re.fullmatch(r"ns\d+", prefix):
                ET.register_namespace(prefix, uri)
        return ET.tostring(self.root, encoding="unicode")

    def register_namespace(self, uri, prefix):
        for key, value in self.namespaces.items():
            if value == uri:
                return key + ":"
        actual = prefix
        while actual in self.namespaces:
            actual += "_"
        self.namespaces[actual] = uri
        return actual + ":"

    def tag(self, name):
        prefix, local = name.split(":")
        return "{" + self.namespaces[prefix] + "}" + local

    def parent(self, path, create=False):
        node = self.root.find(f".//{RDF}Description")
        parts = path.split("/")
        for part in parts[:-1]:
            child = node.find(self.tag(part))
            if child is None:
                if not create:
                    return None, self.tag(parts[-1])
                child = ET.SubElement(node, self.tag(part))
            nested = child.find(RDF + "Description")
            node = nested if nested is not None else child
        return node, self.tag(parts[-1])

    def node(self, path):
        parent, tag = self.parent(path)
        return parent.find(tag) if parent is not None else None

    def set_property(self, ns, path, value):
        path = self._qualified(ns, path)
        parent, tag = self.parent(path, True)
        node = parent.find(tag)
        if node is not None:
            node.text = value
        else:
            parent.set(tag, value)

    def delete_property(self, ns, path):
        path = self._qualified(ns, path)
        match = re.fullmatch(r"(.+)\[(\d+)\]", path)
        if match:
            node = self.node(match[1])
            node[0].remove(node[0][int(match[2]) - 1])
            return
        parent, tag = self.parent(path)
        if parent is not None:
            parent.attrib.pop(tag, None)
            child = parent.find(tag)
            if child is not None:
                parent.remove(child)

    def set_array_item(self, ns, path, index, value):
        array = self.node(path)[0]
        if index == len(array) + 1:
            ET.SubElement(array, RDF + "li").text = value
        else:
            array[index - 1].text = value

    def append_array_item(self, ns, path, value, array_options=None):
        path = self._qualified(ns, path)
        node = self.node(path)
        if node is None:
            parent, tag = self.parent(path, True)
            node = ET.SubElement(parent, tag)
            ET.SubElement(node, RDF + ("Seq" if array_options.get("prop_array_is_ordered") else "Bag"))
        ET.SubElement(node[0], RDF + "li").text = value

    def _qualified(self, ns, path):
        return path if ':' in path else self.register_namespace(ns, 'p') + path

    def does_property_exist(self, ns, path):
        parent, tag = self.parent(self._qualified(ns, path))
        return parent is not None and (tag in parent.attrib or parent.find(tag) is not None)

    def get_property(self, ns, path):
        parent, tag = self.parent(self._qualified(ns, path))
        if parent is not None:
            if tag in parent.attrib:
                return parent.attrib[tag]
            node = parent.find(tag)
            if node is not None and not len(node):
                return node.text or ''
        raise KeyError(path)

    def set_localized_text(self, ns, path, generic, language, value):
        node = self.node(path)
        if node is None:
            parent, tag = self.parent(path, True)
            node = ET.SubElement(parent, tag)
            ET.SubElement(node, RDF + "Alt")
        array = node[0]
        # Model the toolkit behavior that synchronizes an existing sole
        # language. Production must restore it when only x-default is mapped.
        if len(array) == 1:
            array[0].text = value
        item = ET.Element(RDF + "li", {LANG: language})
        item.text = value
        array.insert(0, item)

"""Standard-library XMP sidecar editing; deliberately not a complete XMP SDK.

Keep the XML DOM, including namespace declarations, unknown nodes, comments and
packet processing instructions. Only supported literal/array/struct paths are
edited. No image containers, alias normalization or RDF inference are provided.
"""
from xml.dom import Node, minidom
from xml.parsers import expat
import re

from ._namespaces import RDF, XML, XMLNS, XMP_META, PREFERRED_PREFIXES


def elements(node):
    return [child for child in node.childNodes if child.nodeType == Node.ELEMENT_NODE]


def matches(node, uri, name):
    return node.namespaceURI == uri and node.localName == name


def literal(node):
    if elements(node) or node.hasAttributeNS(RDF, "resource"):
        raise ValueError("Expected literal XMP text")
    return "".join(c.data for c in node.childNodes if c.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE))


class XmlPacket:
    """Small XMP packet API for the codecs used by sidecar-tools."""

    def __init__(self, source=""):
        source = source or (f'<x:xmpmeta xmlns:x="{XMP_META}" '
                            f'xmlns:rdf="{RDF}"><rdf:RDF><rdf:Description rdf:about=""/>'
                            '</rdf:RDF></x:xmpmeta>')
        parser = expat.ParserCreate()
        def reject_doctype(*args):
            raise ValueError("DTD and entity declarations are not supported in XMP sidecars")
        parser.StartDoctypeDeclHandler = reject_doctype
        parser.Parse(source, True)
        self.dom = minidom.parseString(source)
        root = self.dom.documentElement
        if matches(root, RDF, "RDF"):
            self.rdf = root
        elif matches(root, XMP_META, "xmpmeta"):
            candidates = [c for c in elements(root) if matches(c, RDF, "RDF")]
            if len(candidates) != 1:
                raise ValueError("XMP must contain exactly one RDF root")
            self.rdf = candidates[0]
        else:
            raise ValueError("Expected x:xmpmeta or rdf:RDF")
        if any(not matches(c, RDF, "Description") for c in elements(self.rdf)):
            raise ValueError("Only rdf:Description subjects are supported")
        self.namespaces = {"xml": XML}
        self.registered = {}
        self.used_prefixes = set()
        for node in self.dom.getElementsByTagName("*"):
            for attr in node.attributes.values():
                if attr.namespaceURI == XMLNS:
                    prefix = "" if attr.name == "xmlns" else attr.localName
                    self.used_prefixes.add(prefix)
                    # Paths use our globally unambiguous registered prefixes.
                    if prefix in self.namespaces and self.namespaces[prefix] != attr.value:
                        self.namespaces[prefix] = None
                    else:
                        self.namespaces[prefix] = attr.value

    def clone(self):
        return XmlPacket(self.serialize_to_str())

    def serialize_to_str(self):
        return self.dom.toxml()

    def register_namespace(self, uri, prefix):
        if uri in self.registered:
            return self.registered[uri] + ":"
        for existing, namespace in self.namespaces.items():
            if existing and namespace == uri and self.dom.documentElement.getAttributeNS(XMLNS, existing) == uri:
                self.registered[uri] = existing
                return existing + ":"
        prefix = prefix.rstrip(":")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9.-]*", prefix) or prefix.lower().startswith("xml"):
            if uri == XML and prefix == "xml":
                return "xml:"
            raise ValueError("Invalid namespace prefix")
        # A fresh globally unused prefix cannot be shadowed in nested structures.
        while prefix in self.used_prefixes:
            prefix += "_"
        self.namespaces[prefix] = uri
        self.dom.documentElement.setAttributeNS(XMLNS, "xmlns:" + prefix, uri)
        # Keep runtime registrations separate from original scoped declarations.
        self.used_prefixes.add(prefix)
        self.registered[uri] = prefix
        return prefix + ":"

    def _parts(self, ns, path):
        result = []
        for component in path.split("/"):
            indexed = re.fullmatch(r"(.+)\[([1-9][0-9]*)\]", component)
            index = int(indexed[2]) if indexed else None
            if indexed:
                component = indexed[1]
            if ":" in component:
                prefix, name = component.split(":", 1)
                uri = self.namespaces.get(prefix)
                if not uri:
                    raise ValueError(f"Unknown or ambiguous namespace prefix: {prefix}")
            else:
                uri, name = ns, component
            if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9.-]*", name):
                raise ValueError(f"Unsupported XMP path: {path}")
            result.append((uri, name, index))
        return result

    def _new(self, uri, name):
        # Reuse a root declaration only when it is globally unambiguous.
        prefix = self.register_namespace(uri, PREFERRED_PREFIXES.get(uri, "p")).rstrip(":")
        return self.dom.createElementNS(uri, prefix + ":" + name)

    def _locate(self, ns, path, create=False):
        parts = self._parts(ns, path)
        descriptions = elements(self.rdf)
        uri, name, _ = parts[0]
        candidates = [d for d in descriptions if d.hasAttributeNS(uri, name) or
                      any(matches(c, uri, name) for c in elements(d))]
        if len(candidates) > 1:
            raise ValueError("Property occurs in multiple RDF descriptions")
        if candidates:
            parent = candidates[0]
        elif create:
            subjects = {d.getAttributeNS(RDF, "about") for d in descriptions}
            if len(subjects) > 1:
                raise ValueError("Cannot choose between multiple RDF subjects")
            if not descriptions:
                d = self._new(RDF, "Description")
                d.setAttributeNS(RDF, "rdf:about", "")
                d.setAttributeNS(XMLNS, "xmlns:rdf", RDF)
                self.rdf.appendChild(d)
                descriptions = [d]
            parent = descriptions[0]
        else:
            return None, None, parts[-1][:2]
        for index, (uri, name, item_index) in enumerate(parts):
            nodes = [c for c in elements(parent) if matches(c, uri, name)]
            attr = parent.getAttributeNodeNS(uri, name)
            if len(nodes) + int(attr is not None) > 1:
                raise ValueError("Duplicate XMP property representation")
            node = attr if attr is not None else nodes[0] if nodes else None
            if item_index is not None:
                if node is None:
                    if create:
                        raise IndexError(item_index)
                    return None, None, parts[-1][:2]
                containers = elements(node) if node.nodeType == Node.ELEMENT_NODE else []
                if (len(containers) != 1 or containers[0].namespaceURI != RDF
                        or containers[0].localName not in ("Bag", "Seq", "Alt")
                        or any(not matches(c, RDF, "li") for c in elements(containers[0]))):
                    raise ValueError("Expected RDF array")
                parent = containers[0]
                items = elements(parent)
                if item_index > len(items):
                    if create:
                        raise IndexError(item_index)
                    return None, None, parts[-1][:2]
                node = items[item_index - 1]
            if index == len(parts) - 1:
                return parent, node, (uri, name)
            if node is None:
                if not create:
                    return None, None, parts[-1][:2]
                node = self._new(uri, name)
                node.setAttributeNS(XMLNS, "xmlns:rdf", RDF)
                node.setAttributeNS(RDF, "rdf:parseType", "Resource")
                parent.appendChild(node)
            if node.nodeType != Node.ELEMENT_NODE or node.hasAttributeNS(RDF, "resource"):
                raise ValueError("Expected XMP structure")
            children = elements(node)
            nested = [c for c in children if matches(c, RDF, "Description")]
            if nested:
                if len(children) != 1:
                    raise ValueError("Ambiguous XMP structure")
                parent = nested[0]
            else:
                if any(c.namespaceURI == RDF for c in children) or any(
                        c.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE) and c.data.strip()
                        for c in node.childNodes):
                    raise ValueError("Expected XMP structure")
                parent = node

    def does_property_exist(self, ns, path):
        return self._locate(ns, path)[1] is not None

    def get_property(self, ns, path):
        node = self._locate(ns, path)[1]
        if node is None:
            raise KeyError(path)
        return node.value if node.nodeType == Node.ATTRIBUTE_NODE else literal(node)

    def _set_text(self, node, value):
        literal(node)
        for child in list(node.childNodes):
            if child.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE):
                node.removeChild(child)
        node.appendChild(self.dom.createTextNode(str(value)))

    def set_property(self, ns, path, value):
        parent, node, (uri, name) = self._locate(ns, path, True)
        if node is None:
            node = self._new(uri, name)
            parent.appendChild(node)
        if node.nodeType == Node.ATTRIBUTE_NODE:
            node.value = str(value)
        else:
            self._set_text(node, value)

    def _array(self, ns, path, kind=None, create=False):
        parent, node, (uri, name) = self._locate(ns, path, create)
        if node is None and create:
            node = self._new(uri, name)
            parent.appendChild(node)
            node.appendChild(self._new(RDF, kind))
        if node is None:
            raise KeyError(path)
        children = elements(node) if node.nodeType == Node.ELEMENT_NODE else []
        if len(children) != 1 or children[0].namespaceURI != RDF or children[0].localName not in ("Alt", "Bag", "Seq"):
            raise ValueError("Expected RDF array")
        array = children[0]
        if kind and array.localName != kind:
            raise ValueError("Unexpected RDF array kind")
        if any(not matches(c, RDF, "li") for c in elements(array)):
            raise ValueError("Expected RDF array members")
        return array

    def set_array_item(self, ns, path, index, value):
        array = self._array(ns, path)
        items = elements(array)
        if type(index) is not int or index < 1 or index > len(items) + 1:
            raise IndexError(index)
        if index == len(items) + 1:
            node = self._new(RDF, "li")
            array.appendChild(node)
        else:
            node = items[index - 1]
        self._set_text(node, value)

    def append_array_item(self, ns, path, value, array_options=None):
        kind = "Seq" if (array_options or {}).get("prop_array_is_ordered") else "Bag"
        if array_options is None and self.does_property_exist(ns, path):
            kind = None
        array = self._array(ns, path, kind, True)
        node = self._new(RDF, "li")
        self._set_text(node, value)
        array.appendChild(node)

    def append_array_struct_item(self, ns, path, array_options=None):
        """Append an empty structure and return its one-based array index.

        Populate members through paths such as ``LocationShown[1]/ext:City``.
        This method is specific to the standard-library backend.
        """
        kind = "Seq" if (array_options or {}).get("prop_array_is_ordered") else "Bag"
        if array_options is None and self.does_property_exist(ns, path):
            kind = None
        array = self._array(ns, path, kind, True)
        if array.localName == "Alt":
            raise ValueError("Structures require a Bag or Seq array")
        node = self._new(RDF, "li")
        node.setAttributeNS(RDF, "rdf:parseType", "Resource")
        array.appendChild(node)
        return len(elements(array))

    def set_localized_text(self, ns, path, generic, language, value):
        array = self._array(ns, path, "Alt", True)
        found = [c for c in elements(array) if c.getAttributeNS(XML, "lang") == language]
        if len(found) > 1:
            raise ValueError("Duplicate language")
        node = found[0] if found else self._new(RDF, "li")
        node.setAttributeNS(XML, "xml:lang", language)
        self._set_text(node, value)
        if not found:
            array.insertBefore(node, array.firstChild) if language == "x-default" else array.appendChild(node)

    def get_localized_text(self, ns, path, generic, language):
        array = self._array(ns, path, "Alt")
        for node in elements(array):
            if node.getAttributeNS(XML, "lang") == language:
                return literal(node)
        raise KeyError(language)

    def delete_property(self, ns, path):
        indexed = re.fullmatch(r"(.+)\[(\d+)\]", path)
        if indexed:
            array = self._array(ns, indexed[1])
            index = int(indexed[2])
            if index < 1:
                raise IndexError(index)
            array.removeChild(elements(array)[index - 1])
            return
        parent, node, _ = self._locate(ns, path)
        if node is not None:
            parent.removeAttributeNode(node) if node.nodeType == Node.ATTRIBUTE_NODE else parent.removeChild(node)

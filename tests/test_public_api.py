"""Public package boundaries and standalone XMP file operations."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sidecar_tools import dop, xmp


class PublicApiTests(unittest.TestCase):
    def test_xmp_import_is_independent_of_dop_profiles_and_native_backend(self):
        script = '''
import sys
from sidecar_tools import xmp
packet = xmp.loads()
packet.set_property(xmp.XMP, "Label", "Green")
assert xmp.loads(xmp.dumps(packet)).get_property(xmp.XMP_NS, "Label") == "Green"
for name in ("sidecar_tools.dop", "sidecar_tools.mappings", "sidecar_tools.transfer", "libxmp"):
    assert name not in sys.modules, name
'''
        subprocess.run([sys.executable, '-c', script], check=True, capture_output=True, text=True)

    def test_xmp_files_preserve_unicode_language_and_unknown_fields(self):
        dc = xmp.DC
        packet = xmp.loads()
        packet.set_localized_text(dc, 'title', '', 'x-default', 'Horse & rider')
        packet.set_localized_text(dc, 'title', '', 'cs', 'Kůň a jezdec')
        packet.set_property('urn:example:custom', 'Unmapped', 'Preserve me')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'Photo.xmp'
            xmp.dump(packet, path)
            self.assertIn('Kůň a jezdec', path.read_text(encoding='utf-8'))
            self.assertIn('xmlns:dc="' + xmp.DC + '"', path.read_text(encoding='utf-8'))
            self.assertIn('<dc:title>', path.read_text(encoding='utf-8'))
            path.write_bytes(b'\xef\xbb\xbf' + path.read_bytes())
            restored = xmp.load(path)
            self.assertEqual(restored.get_localized_text(dc, 'title', '', 'cs'), 'Kůň a jezdec')
            self.assertEqual(restored.get_property('urn:example:custom', 'Unmapped'), 'Preserve me')
            path.write_text(' ', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'empty file'):
                xmp.load(path)

    def test_public_creation_and_explicit_format_namespaces(self):
        import sidecar_tools
        from sidecar_tools import Sidecar, create_sidecar, serialize_sidecar, sidecar_path
        from sidecar_tools import sidecars, transfer
        for name in ("Sidecar", "create_sidecar", "serialize_sidecar", "sidecar_path"):
            self.assertIs(getattr(sidecar_tools, name), getattr(sidecars, name))
        for name in ("Document", "DopSyntaxError", "Entry", "Table", "dump", "dumps", "load", "loads"):
            with self.assertRaises(AttributeError):
                getattr(sidecar_tools, name)
        self.assertFalse(hasattr(transfer, "create_dop"))
        self.assertIsInstance(dop.loads("Sidecar = {}"), dop.Document)

from decimal import Decimal
from pathlib import Path
import tempfile
import unittest

from sidecar_tools.dop import Document, DopSyntaxError, Entry, Table, dump, dumps, load, loads

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "photolab" / "10.4" / "Test01.jpg.dop"


class ParserTests(unittest.TestCase):
    def test_real_fixture_and_exact_round_trip(self):
        doc = load(FIXTURE)
        sidecar = doc["Sidecar"]
        self.assertEqual(sidecar["Version"], "21.0")
        item = sidecar["Source"]["Items"].sequence()[0]
        self.assertEqual(item["Rating"], 0)
        self.assertEqual(item["GPSLongitude"], Decimal("14.003333333333334"))
        self.assertEqual(item["Settings"]["Version"], "21.3")
        self.assertEqual(item["Keywords"].sequence(), [])
        self.assertEqual(dumps(doc).encode("utf-8"), FIXTURE.read_bytes())
        self.assertEqual(loads(dumps(doc, preserve_format=False)), doc)

    def test_single_edit_preserves_every_other_byte(self):
        doc = load(FIXTURE)
        doc["Sidecar"]["Source"]["Items"].sequence()[0]["Rating"] = 5
        expected = FIXTURE.read_bytes().replace(b"Rating = 0,", b"Rating = 5,")
        self.assertEqual(dumps(doc).encode(), expected)
        self.assertEqual(loads(dumps(doc)), doc)

    def test_mixed_empty_and_duplicate_tables(self):
        doc = loads('A = { {}, 9, Name = "a", Name = "b", [4] = false, ["x-y"] = nil }')
        table = doc["A"]
        self.assertEqual(table.entries[0].value, Table())
        self.assertIs(table[4], False)
        self.assertIsNone(table["x-y"])
        with self.assertRaises(ValueError):
            table["Name"]
        with self.assertRaises(ValueError):
            table["Name"] = "c"
        with self.assertRaises(ValueError):
            table.sequence()
        self.assertEqual(loads(dumps(doc, preserve_format=False)), doc)

    def test_numeric_precision(self):
        doc = loads('A = { 9007199254740993, -0.0, +2e-90, .5, 1., -8 }')
        values = doc["A"].sequence()
        self.assertEqual(values[0], 9007199254740993)
        self.assertEqual(values[2], Decimal("2e-90"))
        self.assertTrue(values[1].is_signed())
        self.assertEqual(loads(dumps(doc, preserve_format=False)), doc)

    def test_strings_comments_bom_and_crlf(self):
        source = '\ufeff-- header\r\nA = { --[[block]]\r\n text = "žluťoučký\\n\\t\\\\\\\"", flag = true; }\r\n'
        doc = loads(source)
        self.assertEqual(doc["A"]["text"], 'žluťoučký\n\t\\"')
        doc["A"]["flag"] = False
        self.assertEqual(dumps(doc), source.replace("true", "false"))
        self.assertEqual(loads(dumps(doc, preserve_format=False)), doc)

    def test_string_escaping(self):
        for value in ['"', "'", "\\", "\n\t\r\b\f\a\v", "Čeština / 東京", r"C:\photos\new"]:
            with self.subTest(value=value):
                doc = Document(Table([Entry("Value", value)]))
                self.assertEqual(loads(dumps(doc)), doc)

    def test_structure_edit_replaces_only_changed_table(self):
        doc = loads('A = { -- discarded\n one = 1 } -- retained\nB = "same"\n')
        doc["A"]["two"] = 2
        result = dumps(doc)
        self.assertNotIn("discarded", result)
        self.assertIn('-- retained\nB = "same"', result)
        self.assertEqual(loads(result), doc)

    def test_duplicate_entry_edit(self):
        doc = loads("A = { x=1, x=2 }")
        doc["A"].entries[1].value = 3
        self.assertEqual(dumps(doc), "A = { x=1, x=3 }")

    def test_nested_table_replacement_keeps_its_indentation_depth(self):
        doc = loads('Sidecar = { Source = { Items = { { IPTC = {} } } } }')
        canonical = dumps(doc, preserve_format=False)
        doc = loads(canonical)
        item = doc['Sidecar']['Source']['Items'].sequence()[0]
        item['IPTC']['statusTitle'] = 'Title'
        self.assertEqual(dumps(doc), dumps(doc, preserve_format=False))
        # Adding an item-level property replaces the anonymous item itself.
        doc = loads(dumps(doc))
        doc['Sidecar']['Source']['Items'].sequence()[0]['Rating'] = 3
        self.assertEqual(dumps(doc), dumps(doc, preserve_format=False))

    def test_type_change_is_not_hidden_by_python_equality(self):
        doc = loads("A = { x=1, y=0, z=2 }")
        doc["A"]["x"] = True
        doc["A"]["y"] = False
        doc["A"]["z"] = Decimal("2")
        result = dumps(doc)
        self.assertEqual(result, "A = { x=true, y=false, z=2.0 }")

    def test_root_changes(self):
        doc = loads("A = 1")
        doc.root["B"] = Table([Entry(None, "test")])
        self.assertEqual(loads(dumps(doc)), doc)

    def test_invalid_syntax_and_code_are_rejected(self):
        for text in ["", "-- only comment", "A={", "A={a=1 b=2}", 'A="bad\\q"',
                     'A="unfinished', 'A="line\nbreak"', "A=nan", "A=1e", "A={,}",
                     "A={x=1,,}", "A=1 trailing", "A=os.execute('anything')", "return {}",
                     "A=1 + 2", "A={ [true]=1 }", "A=--[[open", "A=[=[long string]=]"]:
            with self.subTest(text=text), self.assertRaises(DopSyntaxError):
                loads(text)

    def test_error_location(self):
        with self.assertRaises(DopSyntaxError) as caught:
            loads("A = {\n  x = @\n}")
        self.assertEqual((caught.exception.line, caught.exception.column), (2, 7))

    def test_depth_limit(self):
        with self.assertRaises(DopSyntaxError):
            loads("A=" + "{" * 130 + "}" * 130)
        with self.assertRaises(ValueError):
            loads("A=1", max_depth=0)
        loads("A={{}}", max_depth=2)
        source = "A=" + "{" * 128 + "}" * 128
        self.assertEqual(dumps(loads(source)), source)
        self.assertEqual(dumps(loads(dumps(loads(source), preserve_format=False))),
                         dumps(loads(source), preserve_format=False))

    def test_decimal_sign_and_precision_edits(self):
        doc = loads("A = { x=0.0, y=1.0 }")
        doc["A"]["x"] = Decimal("-0.0")
        doc["A"]["y"] = Decimal("1.00")
        self.assertEqual(dumps(doc), "A = { x=-0.0, y=1.00 }")

    def test_unsupported_python_values(self):
        for value in [float("nan"), 0.5, Decimal("Infinity"), Decimal("NaN"), [], "\x00"]:
            with self.subTest(value=value), self.assertRaises((ValueError, TypeError)):
                dumps(Document(Table([Entry("A", value)])))

    def test_disk_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "copy.dop"
            dump(load(FIXTURE), path)
            self.assertEqual(path.read_bytes(), FIXTURE.read_bytes())
            self.assertEqual(load(path), load(FIXTURE))

    def test_invalid_value_does_not_truncate_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "copy.dop"
            path.write_text("original")
            with self.assertRaises(TypeError):
                dump(Document(Table([Entry("A", [])])), path)
            self.assertEqual(path.read_text(), "original")


if __name__ == "__main__":
    unittest.main()

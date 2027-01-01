"""Parse the declarative Lua-like subset used by DOP, without executing Lua.

Tables retain ordered named and anonymous entries, including duplicate keys.
Decimal preserves numeric precision. Original text spans allow localized edits.
This is deliberately not a Lua interpreter or a complete Lua grammar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
import re


class DopSyntaxError(ValueError):
    def __init__(self, message: str, source: str, offset: int):
        self.offset = offset
        self.line = source.count("\n", 0, offset) + 1
        self.column = offset - source.rfind("\n", 0, offset)
        super().__init__(f"{message} at line {self.line}, column {self.column}")


@dataclass
class Entry:
    key: str | int | None
    value: Value
    _span: tuple[int, int] | None = field(default=None, repr=False, compare=False)


@dataclass
class Table:
    entries: list[Entry] = field(default_factory=list)

    def __getitem__(self, key: str | int) -> Value:
        matches = [entry for entry in self.entries if entry.key == key]
        if not matches:
            raise KeyError(key)
        if len(matches) != 1:
            raise ValueError(f"Ambiguous duplicate key: {key!r}; use entries")
        return matches[0].value

    def __setitem__(self, key: str | int, value: Value) -> None:
        if type(key) not in (str, int):
            raise TypeError("Named keys must be strings or integers")
        matches = [entry for entry in self.entries if entry.key == key]
        if len(matches) > 1:
            raise ValueError(f"Ambiguous duplicate key: {key!r}; use entries")
        if matches:
            matches[0].value = value
        else:
            self.entries.append(Entry(key, value))

    def sequence(self) -> list[Value]:
        """Return anonymous values; refuse to silently discard named entries."""
        if any(entry.key is not None for entry in self.entries):
            raise ValueError("Table contains named entries")
        return [entry.value for entry in self.entries]


Value = Table | str | int | Decimal | bool | None


@dataclass
class Document:
    root: Table
    _source: str | None = field(default=None, repr=False, compare=False)
    _original: Table | None = field(default=None, repr=False, compare=False)

    def __getitem__(self, key: str) -> Value:
        return self.root[key]


_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_NUMBER = re.compile(r"[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?", re.ASCII)
_RESERVED = {"true", "false", "nil"}
_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f",
            "a": "\a", "v": "\v", '"': '"', "'": "'", "\\": "\\", "/": "/"}


class _Parser:
    def __init__(self, source: str, max_depth: int):
        self.source = source
        self.pos = 1 if source.startswith("\ufeff") else 0
        self.max_depth = max_depth

    def error(self, message: str) -> DopSyntaxError:
        return DopSyntaxError(message, self.source, self.pos)

    def skip(self) -> None:
        while self.pos < len(self.source):
            if self.source[self.pos].isspace():
                self.pos += 1
            elif self.source.startswith("--[[", self.pos):
                end = self.source.find("]]", self.pos + 4)
                if end < 0:
                    raise self.error("Unterminated block comment")
                self.pos = end + 2
            elif self.source.startswith("--", self.pos):
                end = self.source.find("\n", self.pos)
                self.pos = len(self.source) if end < 0 else end + 1
            else:
                return

    def accept(self, token: str) -> bool:
        self.skip()
        if self.source.startswith(token, self.pos):
            self.pos += len(token)
            return True
        return False

    def expect(self, token: str) -> None:
        if not self.accept(token):
            raise self.error(f"Expected {token!r}")

    def string(self) -> str:
        quote = self.source[self.pos]
        self.pos += 1
        result = []
        while self.pos < len(self.source):
            char = self.source[self.pos]
            self.pos += 1
            if char == quote:
                return "".join(result)
            if char in "\r\n" or ord(char) < 32:
                raise self.error("Unescaped control character in string")
            if char == "\\":
                if self.pos >= len(self.source):
                    raise self.error("Unterminated escape")
                escape = self.source[self.pos]
                self.pos += 1
                if escape not in _ESCAPES:
                    raise self.error(f"Unsupported escape: \\{escape}")
                char = _ESCAPES[escape]
            result.append(char)
        raise self.error("Unterminated string")

    def value(self, depth: int) -> Value:
        self.skip()
        if self.pos >= len(self.source):
            raise self.error("Expected value")
        char = self.source[self.pos]
        if char == "{":
            if depth >= self.max_depth:
                raise self.error("Maximum table nesting exceeded")
            self.pos += 1
            table = Table()
            while not self.accept("}"):
                table.entries.append(self.entry(depth + 1))
                if self.accept(",") or self.accept(";"):
                    continue
                self.expect("}")
                break
            return table
        if char in "\"'":
            return self.string()
        number = _NUMBER.match(self.source, self.pos)
        if number:
            self.pos = number.end()
            token = number.group()
            return Decimal(token) if any(c in token for c in ".eE") else int(token)
        identifier = _IDENTIFIER.match(self.source, self.pos)
        if identifier and identifier.group() in _RESERVED:
            self.pos = identifier.end()
            return {"true": True, "false": False, "nil": None}[identifier.group()]
        raise self.error("Expected table, string, number, boolean or nil")

    def entry(self, depth: int, *, root: bool = False) -> Entry:
        self.skip()
        key = None
        start = self.pos
        match = _IDENTIFIER.match(self.source, self.pos)
        if match and match.group() not in _RESERVED:
            self.pos = match.end()
            if self.accept("="):
                key = match.group()
            else:
                self.pos = start
        elif not root and self.accept("["):
            key = self.value(depth)
            if type(key) not in (str, int):
                raise self.error("Bracket key must be a string or integer")
            self.expect("]")
            self.expect("=")
        if root and key is None:
            raise self.error("Expected top-level name = value")
        self.skip()
        start = self.pos
        value = self.value(depth)
        return Entry(key, value, (start, self.pos))

    def parse(self) -> Table:
        table = Table()
        self.skip()
        while self.pos < len(self.source):
            table.entries.append(self.entry(0, root=True))
            if not self.accept(","):
                self.accept(";")
            self.skip()
        if not table.entries:
            raise self.error("Expected at least one top-level assignment")
        return table


def loads(source: str, *, max_depth: int = 128) -> Document:
    """Parse DOP text; unsupported syntax raises an error with line and column."""
    if not 1 <= max_depth <= 128:
        raise ValueError("max_depth must be between 1 and 128")
    root = _Parser(source, max_depth).parse()
    return Document(root, source, _snapshot(root))


def _snapshot(table: Table) -> Table:
    # Explicit cloning avoids deepcopy's many stack frames per dataclass layer.
    return Table([Entry(entry.key, _snapshot(entry.value) if isinstance(entry.value, Table)
                        else entry.value, entry._span) for entry in table.entries])


def load(path: str | Path, *, max_depth: int = 128) -> Document:
    with open(path, encoding="utf-8", newline="") as stream:
        return loads(stream.read(), max_depth=max_depth)


def _quote(value: str) -> str:
    escapes = {value: "\\" + key for key, value in _ESCAPES.items()
               if key not in ("'", "/")}
    result = []
    for char in value:
        if char in escapes:
            result.append(escapes[char])
        elif ord(char) < 32:
            raise ValueError(f"Unsupported control character: {ord(char)}")
        else:
            result.append(char)
    return '"' + "".join(result) + '"'


def _key(key: str | int | None) -> str:
    if key is None:
        return ""
    if isinstance(key, str):
        if _IDENTIFIER.fullmatch(key) and key not in _RESERVED:
            return key + " = "
        return "[" + _quote(key) + "] = "
    if type(key) is int:
        return f"[{key}] = "
    raise TypeError("Keys must be strings, integers or None")


def _format(value: Value, depth: int = 0) -> str:
    if depth > 128:
        raise ValueError("Maximum table nesting exceeded (possibly cyclic table)")
    if isinstance(value, Table):
        if not value.entries:
            return "{}"
        body = "".join("    " * (depth + 1) + _key(entry.key)
                       + _format(entry.value, depth + 1) + ",\n" for entry in value.entries)
        return "{\n" + body + "    " * depth + "}"
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return _quote(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("DOP numbers must be finite")
        text = str(value)
        return text if any(c in text for c in ".eE") else text + ".0"
    if type(value) is int:
        return str(value)
    raise TypeError(f"Unsupported DOP value: {type(value).__name__}; use Decimal for fractions")


def _same_shape(current: Table, original: Table) -> bool:
    return len(current.entries) == len(original.entries) and all(
        type(a.key) is type(b.key) and a.key == b.key
        for a, b in zip(current.entries, original.entries))


def _replacements(current: Table, original: Table, depth: int = -1) -> list[tuple[int, int, str]]:
    replacements = []
    for entry, old in zip(current.entries, original.entries):
        value, previous = entry.value, old.value
        if isinstance(value, Table) and isinstance(previous, Table) and _same_shape(value, previous):
            replacements.extend(_replacements(value, previous, depth + 1))
        elif (type(value) is not type(previous) or value != previous
              or (isinstance(value, Decimal) and isinstance(previous, Decimal)
                  and value.as_tuple() != previous.as_tuple())):
            assert old._span is not None
            replacements.append((*old._span, _format(value, depth + 1)))
    return replacements


def dumps(document: Document, *, preserve_format: bool = True) -> str:
    """Keep untouched source verbatim; reformat only replaced values/tables.

    Changes to table membership replace that table, dropping its old comments.
    Set preserve_format=False for canonical formatting of the whole document.
    """
    for entry in document.root.entries:
        if not isinstance(entry.key, str) or not _IDENTIFIER.fullmatch(entry.key) or entry.key in _RESERVED:
            raise ValueError("Top-level entries must have identifier keys")
    if not document.root.entries:
        raise ValueError("Document must contain at least one assignment")
    if (preserve_format and document._source is not None and document._original is not None
            and _same_shape(document.root, document._original)):
        text = document._source
        for start, end, replacement in reversed(_replacements(document.root, document._original)):
            text = text[:start] + replacement + text[end:]
        return text
    return "\n".join(_key(entry.key) + _format(entry.value) for entry in document.root.entries) + "\n"


def dump(document: Document, path: str | Path, *, preserve_format: bool = True) -> None:
    # Serialize first, so invalid values cannot truncate an existing file.
    text = dumps(document, preserve_format=preserve_format)
    with open(path, "w", encoding="utf-8", newline="") as stream:
        stream.write(text)

"""Parser for QNX mkifs (QNX 8.0) buildfiles.

Grammar (QNX 8.0 Neutrino Utilities Reference, mkifs):
  - Each line: [attributes] file_specification (both optional).
  - '#' starts a comment (must be preceded by a space, or at line start);
    inside inline files '#' is NOT a comment.
  - Attributes on the same line as a filename modify only that file;
    attributes on a line by themselves are "sticky" and modify all
    subsequent files.
  - Attributes are enclosed in square brackets; multiple attributes go
    in ONE pair of brackets: [uid=5 gid=5] (correct),
    [uid=5] [gid=5] (incorrect - flagged by the validator, parsed here).
  - Boolean attributes: +name / -name. Value attributes: name=value
    (no spaces around '='). A leading '?' makes it conditional.
  - file_specification forms:
      path                  (copied from host, placed by prefix)
      target_path=host_path (fetched from host, placed at target)
      target_path={...}     (inline file; contents inside braces)
  - Inline contents cannot be on the same line as the opening/closing
    brace. Inside an inline file, '\\' escapes the next character
    (including '}' and newline); '#' is literal.
  - Outside inline files, '\\' escapes another backslash, a newline
    (line continuation), '$', '"' or ']' (inside an attribute spec).
  - A filename may be double-quoted if it contains spaces.

This module is pure Python stdlib. It does NOT run mkifs and does NOT
need QNX, the SDP, or QEMU.
"""

try:  # package import (src.parser)
    from .attributes import attribute_kind, is_known_attribute
except ImportError:  # top-level import (src/ on sys.path)
    from attributes import attribute_kind, is_known_attribute


class ParseError(Exception):
    """Hard syntax error in a buildfile."""

    def __init__(self, message, line=None):
        self.message = message
        self.line = line
        super().__init__(self._format())

    def _format(self):
        if self.line is not None:
            return "line %d: %s" % (self.line, self.message)
        return self.message


class Attribute:
    """One attribute token, e.g. +script, uid=5, ?+bigendian."""

    __slots__ = ("name", "kind", "sign", "value", "conditional", "line")

    def __init__(self, name, kind, sign=None, value=None,
                 conditional=False, line=None):
        self.name = name
        self.kind = kind            # 'bool' | 'value' | 'bare' | 'bool_or_bare'
        self.sign = sign            # '+' | '-' | None (bool only)
        self.value = value          # str | None (value only)
        self.conditional = conditional  # '?' prefix
        self.line = line

    def __repr__(self):
        parts = []
        if self.conditional:
            parts.append("?")
        if self.sign:
            parts.append(self.sign)
        parts.append(self.name)
        if self.value is not None:
            parts.append("=" + self.value)
        return "<Attr %s>" % "".join(parts)

    def render(self):
        """Render back to buildfile attribute syntax (inside brackets)."""
        out = ""
        if self.conditional:
            out += "?"
        if self.sign:
            out += self.sign
        out += self.name
        if self.value is not None:
            out += "=" + self.value
        return out


class FileEntry:
    """One file specification line in a buildfile."""

    __slots__ = ("attributes", "sticky", "target", "host", "inline",
                 "line", "raw")

    def __init__(self, attributes, target, host=None, inline=None,
                 sticky=None, line=None, raw=None):
        self.attributes = attributes  # own (line) attributes, list[Attribute]
        self.sticky = sticky or []    # sticky attributes in effect, list[Attribute]
        self.target = target          # target path in the image (str)
        self.host = host              # host path (str) or None
        self.inline = inline          # inline content (str) or None
        self.line = line
        self.raw = raw

    @property
    def effective_attributes(self):
        """Sticky attributes overridden by same-name line attributes."""
        merged = {}
        order = []
        for attr in self.sticky:
            if attr.name not in merged:
                order.append(attr.name)
            merged[attr.name] = attr
        for attr in self.attributes:
            if attr.name not in merged:
                order.append(attr.name)
            merged[attr.name] = attr
        return [merged[name] for name in order]

    @property
    def is_bootstrap(self):
        return self.target == ".bootstrap"

    @property
    def is_script(self):
        return self.target == ".script"

    @property
    def is_link(self):
        for attr in self.effective_attributes:
            if attr.name == "type" and attr.value == "link":
                return True
        return False

    def __repr__(self):
        return "<File %s line=%s>" % (self.target, self.line)


class StickyAttribute:
    """A line containing only attributes (applies to subsequent files)."""

    __slots__ = ("attributes", "line", "raw")

    def __init__(self, attributes, line=None, raw=None):
        self.attributes = attributes
        self.line = line
        self.raw = raw

    def __repr__(self):
        return "<Sticky %s line=%s>" % (
            " ".join(a.render() for a in self.attributes), self.line)


class Buildfile:
    """Parsed buildfile: ordered entries + parse diagnostics."""

    def __init__(self, entries=None, diagnostics=None, source_name=None):
        self.entries = entries or []
        self.diagnostics = diagnostics or []  # soft issues (dicts)
        self.source_name = source_name

    @property
    def files(self):
        return [e for e in self.entries if isinstance(e, FileEntry)]

    @property
    def bootstrap(self):
        for entry in self.files:
            if entry.is_bootstrap:
                return entry
        return None

    @property
    def script(self):
        for entry in self.files:
            if entry.is_script:
                return entry
        return None


# ---------------------------------------------------------------------------
# Lexer helpers
# ---------------------------------------------------------------------------

def _strip_comment(line):
    """Remove a '#' comment from a line (outside inline files).

    A '#' starts a comment when it is at the start of the line (after
    whitespace) or preceded by whitespace, and is not inside double
    quotes or square brackets.
    """
    in_quote = False
    bracket_depth = 0
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            i += 2
            continue
        if ch == '"':
            in_quote = not in_quote
        elif not in_quote:
            if ch == "[":
                bracket_depth += 1
            elif ch == "]":
                bracket_depth = max(0, bracket_depth - 1)
            elif ch == "#":
                if bracket_depth == 0:
                    if i == 0 or line[i - 1] in (" ", "\t"):
                        return line[:i]
        i += 1
    return line


def _unescape_inline(raw):
    """Unescape inline-file content: '\\X' -> 'X' for any char X."""
    out = []
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch == "\\" and i + 1 < len(raw):
            out.append(raw[i + 1])
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _parse_quoted(text, pos):
    """Parse a double-quoted string starting at text[pos] == '"'.
    Returns (value, next_pos). Handles \\, \", \\$ escapes."""
    assert text[pos] == '"'
    out = []
    i = pos + 1
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt in ('\\', '"', "$"):
                out.append(nxt)
            else:
                out.append("\\")
                out.append(nxt)
            i += 2
            continue
        if ch == '"':
            return "".join(out), i + 1
        out.append(ch)
        i += 1
    raise ParseError("unterminated quoted string")


def _parse_attribute_token(token, line_no):
    """Parse one attribute token into an Attribute (or None if empty)."""
    if not token:
        return None
    conditional = False
    if token.startswith("?"):
        conditional = True
        token = token[1:]
    sign = None
    if token[:1] in ("+", "-"):
        sign = token[0]
        token = token[1:]
    if "=" in token:
        name, value = token.split("=", 1)
        name = name.strip()
        value = value.strip()
        if not name:
            raise ParseError("empty attribute name in '%s'" % token,
                             line=line_no)
        kind = attribute_kind(name) or "value"
        return Attribute(name, kind, sign=sign, value=value,
                         conditional=conditional, line=line_no)
    name = token.strip()
    if not name:
        return None
    kind = attribute_kind(name)
    if kind is None:
        # Unknown bare token: treat as bare; the validator flags it.
        kind = "bare"
    if sign is not None and kind in ("value", "bare"):
        # e.g. +uid is nonsense; keep the sign so the validator can flag it.
        pass
    return Attribute(name, kind, sign=sign, conditional=conditional,
                     line=line_no)


def _parse_attribute_group(group_text, line_no, diagnostics):
    """Parse the inside of one [...] group into a list of Attributes.

    Special case: linker= may carry a bracketed id and a spec after it,
    e.g. linker= [id] spec -- the remainder of the group is its value.
    """
    attrs = []
    i = 0
    n = len(group_text)
    while i < n:
        # Skip whitespace.
        while i < n and group_text[i] in (" ", "\t"):
            i += 1
        if i >= n:
            break
        # Read one token (respecting quotes and nested brackets for linker).
        start = i
        in_quote = False
        while i < n:
            ch = group_text[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_quote = not in_quote
                i += 1
                continue
            if not in_quote and ch in (" ", "\t"):
                break
            i += 1
        token = group_text[start:i]
        if not token:
            break
        # linker= swallows the rest of the group as its value.
        base = token.lstrip("?").lstrip("+-")
        if base.startswith("linker="):
            rest = group_text[i:].strip()
            value = token.split("=", 1)[1]
            if rest:
                value = (value + " " + rest).strip()
            cond = token.startswith("?")
            attrs.append(Attribute(
                "linker", "value", value=value,
                conditional=cond, line=line_no))
            break
        attr = _parse_attribute_token(token, line_no)
        if attr is not None:
            attrs.append(attr)
    return attrs


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

class Parser:
    def __init__(self, source_name=None):
        self.source_name = source_name
        self.entries = []
        self.diagnostics = []
        self.sticky = []  # sticky attributes currently in effect

    def parse(self, text):
        lines = text.split("\n")
        i = 0
        total = len(lines)
        while i < total:
            # Build one logical line (backslash-newline continuation,
            # outside inline files).
            start_line = i + 1
            logical = lines[i]
            while logical.rstrip("\r").endswith("\\") and \
                    self._trailing_backslash_count(
                        logical.rstrip("\r")) % 2 == 1:
                # Continuation: strip the trailing backslash and join.
                logical = logical.rstrip("\r")[:-1]
                i += 1
                if i >= total:
                    break
                logical += lines[i]
            raw_logical = logical
            line_no = start_line
            i += 1

            stripped = _strip_comment(raw_logical).strip()
            if not stripped:
                continue

            # Parse leading attribute groups.
            attrs = []
            group_count = 0
            rest = stripped
            while rest.startswith("["):
                depth = 0
                j = 0
                in_quote = False
                while j < len(rest):
                    ch = rest[j]
                    if ch == "\\" and j + 1 < len(rest):
                        j += 2
                        continue
                    if ch == '"':
                        in_quote = not in_quote
                    elif not in_quote:
                        if ch == "[":
                            depth += 1
                        elif ch == "]":
                            depth -= 1
                            if depth == 0:
                                break
                    j += 1
                if depth != 0:
                    raise ParseError("unbalanced '[' in attribute group",
                                     line=line_no)
                group_text = rest[1:j]
                group_count += 1
                attrs.extend(_parse_attribute_group(group_text, line_no,
                                                    self.diagnostics))
                rest = rest[j + 1:].strip()

            if group_count > 1:
                self.diagnostics.append({
                    "line": line_no,
                    "code": "split-attributes",
                    "severity": "warning",
                    "message": "Attributes split across %d bracket groups; "
                               "combine them in one pair of brackets "
                               "([uid=5 gid=5], not [uid=5] [gid=5])."
                               % group_count,
                })

            if not rest:
                # Sticky attribute line (or empty after attributes).
                if attrs:
                    self.entries.append(
                        StickyAttribute(attrs, line=line_no,
                                        raw=raw_logical))
                    self.sticky = list(attrs)
                continue

            # Parse the file specification.
            entry = self._parse_file_spec(rest, attrs, line_no,
                                          raw_logical, lines, i, total)
            # _parse_file_spec may consume extra lines (inline file);
            # it returns (entry, new_index).
            entry_obj, i = entry
            entry_obj.sticky = list(self.sticky)
            self.entries.append(entry_obj)

        return Buildfile(self.entries, self.diagnostics,
                         source_name=self.source_name)

    @staticmethod
    def _trailing_backslash_count(text):
        count = 0
        k = len(text) - 1
        while k >= 0 and text[k] == "\\":
            count += 1
            k -= 1
        return count

    def _parse_file_spec(self, rest, attrs, line_no, raw_logical,
                         lines, index, total):
        """Parse target[=host|={inline}] starting at `rest`.
        Returns (FileEntry, new_line_index)."""
        pos = 0
        n = len(rest)
        # Target path (possibly quoted).
        if rest.startswith('"'):
            target, pos = _parse_quoted(rest, 0)
        else:
            start = 0
            while pos < n and rest[pos] not in (" ", "\t", "="):
                if rest[pos] == "\\" and pos + 1 < n:
                    pos += 2
                    continue
                pos += 1
            target = rest[start:pos]
        if not target:
            raise ParseError("missing file path", line=line_no)
        # Unescape a bare target path (\\ -> \, \$ -> $, etc.).
        if not rest.startswith('"'):
            target = target.replace("\\\\", "\\").replace("\\$", "$")

        # Skip spaces, look for '='.
        while pos < n and rest[pos] in (" ", "\t"):
            pos += 1
        host = None
        inline = None
        if pos < n and rest[pos] == "=":
            pos += 1
            while pos < n and rest[pos] in (" ", "\t"):
                pos += 1
            if pos < n and rest[pos] == "{":
                # Inline file. Nothing may follow '{' on this line.
                after = rest[pos + 1:].strip()
                if after:
                    raise ParseError(
                        "inline file contents cannot be on the same line "
                        "as the opening brace", line=line_no)
                # Collect raw lines until a line that is exactly '}'.
                raw_lines = []
                j = index
                closed = False
                while j < total:
                    candidate = lines[j]
                    if candidate.strip() == "}":
                        closed = True
                        j += 1
                        break
                    raw_lines.append(candidate)
                    j += 1
                if not closed:
                    raise ParseError(
                        "unterminated inline file for '%s' "
                        "(missing closing '}')" % target, line=line_no)
                inline = _unescape_inline("\n".join(raw_lines))
                return FileEntry(attrs, target, host=None, inline=inline,
                                 line=line_no, raw=raw_logical), j
            # Host path (possibly quoted).
            if pos < n and rest[pos] == '"':
                host, pos = _parse_quoted(rest, pos)
            else:
                start = pos
                while pos < n and rest[pos] not in (" ", "\t"):
                    if rest[pos] == "\\" and pos + 1 < n:
                        pos += 2
                        continue
                    pos += 1
                host = rest[start:pos]
                host = host.replace("\\\\", "\\").replace("\\$", "$")
            # Trailing junk after host path?
            tail = rest[pos:].strip()
            if tail:
                # A stray token after the host path is a syntax error,
                # but be lenient: record a diagnostic and keep parsing.
                self.diagnostics.append({
                    "line": line_no,
                    "code": "trailing-junk",
                    "severity": "warning",
                    "message": "Unexpected text after host path: %r" % tail,
                })
        return FileEntry(attrs, target, host=host, inline=inline,
                         line=line_no, raw=raw_logical), index


def parse_buildfile(text, source_name=None):
    """Parse buildfile text into a Buildfile (raises ParseError)."""
    return Parser(source_name=source_name).parse(text)


def parse_buildfile_file(path, source_name=None):
    """Parse a buildfile from disk (raises ParseError, OSError)."""
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    return parse_buildfile(text, source_name=source_name or path)

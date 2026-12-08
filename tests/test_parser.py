"""Tests for the mkifs buildfile parser (stdlib unittest only).

Run:  python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from parser import (  # noqa: E402
    Buildfile,
    FileEntry,
    ParseError,
    StickyAttribute,
    parse_buildfile,
)
from attributes import is_known_attribute  # noqa: E402


DOCS_EXAMPLE = """\
[virtual=x86_64,bios] .bootstrap = {
    startup-x86
    PATH=/proc/boot
    procnto-smp-instr
}
[+script] .script = {
    devc-con -n9 &
    reopen /dev/con1
    [+session] esh &
}
libc.so
libgcc_s.so.1
/usr/lib/ldqnx-64.so.2=ldqnx-64.so.2
devc-c
"""


class TestDocsExample(unittest.TestCase):
    def test_parses_docs_example(self):
        bf = parse_buildfile(DOCS_EXAMPLE)
        files = bf.files
        # .bootstrap, .script, libc.so, libgcc_s.so.1,
        # /usr/lib/ldqnx-64.so.2, devc-c
        self.assertEqual(len(files), 6)
        self.assertEqual(files[0].target, ".bootstrap")
        self.assertTrue(files[0].is_bootstrap)
        self.assertIn("startup-x86", files[0].inline)
        self.assertIn("procnto-smp-instr", files[0].inline)
        virtual = [a for a in files[0].attributes if a.name == "virtual"]
        self.assertEqual(len(virtual), 1)
        self.assertEqual(virtual[0].value, "x86_64,bios")
        self.assertEqual(files[1].target, ".script")
        self.assertTrue(files[1].is_script)
        script = [a for a in files[1].attributes if a.name == "script"]
        self.assertEqual(len(script), 1)
        self.assertEqual(script[0].sign, "+")
        self.assertIn("devc-con -n9 &", files[1].inline)
        self.assertEqual(files[2].target, "libc.so")
        self.assertIsNone(files[2].host)
        self.assertEqual(files[4].target, "/usr/lib/ldqnx-64.so.2")
        self.assertEqual(files[4].host, "ldqnx-64.so.2")

    def test_bootstrap_and_script_helpers(self):
        bf = parse_buildfile(DOCS_EXAMPLE)
        self.assertIsNotNone(bf.bootstrap)
        self.assertIsNotNone(bf.script)
        self.assertEqual(bf.bootstrap.target, ".bootstrap")
        self.assertEqual(bf.script.target, ".script")


class TestAttributes(unittest.TestCase):
    def test_combined_bracket(self):
        bf = parse_buildfile("[uid=5 gid=5] filename\n")
        entry = bf.files[0]
        self.assertEqual(len(entry.attributes), 2)
        self.assertEqual(entry.attributes[0].name, "uid")
        self.assertEqual(entry.attributes[0].value, "5")
        self.assertEqual(entry.attributes[1].name, "gid")
        self.assertEqual(entry.attributes[1].value, "5")
        self.assertEqual(len(bf.diagnostics), 0)

    def test_split_brackets_flagged(self):
        bf = parse_buildfile("[uid=5] [gid=5] filename\n")
        self.assertEqual(len(bf.files), 1)
        codes = [d["code"] for d in bf.diagnostics]
        self.assertIn("split-attributes", codes)

    def test_boolean_signs(self):
        bf = parse_buildfile("[+script -raw] foo\n")
        attrs = bf.files[0].attributes
        self.assertEqual(attrs[0].name, "script")
        self.assertEqual(attrs[0].sign, "+")
        self.assertEqual(attrs[1].name, "raw")
        self.assertEqual(attrs[1].sign, "-")

    def test_conditional(self):
        bf = parse_buildfile("[?+bigendian] foo\n")
        attr = bf.files[0].attributes[0]
        self.assertTrue(attr.conditional)
        self.assertEqual(attr.sign, "+")
        self.assertEqual(attr.name, "bigendian")

    def test_sticky_attributes(self):
        bf = parse_buildfile("[data=copy]\ndevc-con\nesh\n")
        self.assertEqual(len(bf.entries), 3)
        self.assertIsInstance(bf.entries[0], StickyAttribute)
        for entry in bf.files:
            sticky_names = [a.name for a in entry.sticky]
            self.assertIn("data", sticky_names)
            eff = [a.name for a in entry.effective_attributes]
            self.assertIn("data", eff)

    def test_sticky_overridden_by_line(self):
        bf = parse_buildfile("[perms=0644]\n[perms=0755] foo\nbar\n")
        foo = bf.files[0]
        bar = bf.files[1]
        foo_perms = [a for a in foo.effective_attributes
                     if a.name == "perms"][0]
        bar_perms = [a for a in bar.effective_attributes
                     if a.name == "perms"][0]
        self.assertEqual(foo_perms.value, "0755")
        self.assertEqual(bar_perms.value, "0644")

    def test_known_attributes(self):
        for name in ("virtual", "script", "type", "data", "uid", "gid",
                     "perms", "prefix", "search", "keeplinked", "raw",
                     "optional", "compress", "ifs_csa", "keepsection"):
            self.assertTrue(is_known_attribute(name), name)

    def test_unknown_attribute_parsed_as_bare(self):
        bf = parse_buildfile("[frobnicate=1] foo\n")
        attr = bf.files[0].attributes[0]
        self.assertEqual(attr.name, "frobnicate")
        self.assertFalse(is_known_attribute("frobnicate"))


class TestFileSpecs(unittest.TestCase):
    def test_type_link(self):
        bf = parse_buildfile("[type=link] /dev/console=/dev/ser1\n")
        entry = bf.files[0]
        self.assertTrue(entry.is_link)
        self.assertEqual(entry.target, "/dev/console")
        self.assertEqual(entry.host, "/dev/ser1")

    def test_comments(self):
        bf = parse_buildfile("# a comment\nfoo # trailing comment\n")
        self.assertEqual(len(bf.files), 1)
        self.assertEqual(bf.files[0].target, "foo")

    def test_hash_inside_inline_is_literal(self):
        bf = parse_buildfile("[+script] .script = {\n    # not a comment\n}\n")
        self.assertIn("# not a comment", bf.files[0].inline)

    def test_quoted_filename(self):
        bf = parse_buildfile('"my file.txt"\n')
        self.assertEqual(bf.files[0].target, "my file.txt")

    def test_line_continuation(self):
        bf = parse_buildfile("[uid=5 \\\n gid=5] filename\n")
        entry = bf.files[0]
        names = [a.name for a in entry.attributes]
        self.assertIn("uid", names)
        self.assertIn("gid", names)

    def test_inline_escaped_brace(self):
        bf = parse_buildfile(".script = {\n    echo \\}\n}\n")
        self.assertIn("echo }", bf.files[0].inline)

    def test_empty_buildfile(self):
        bf = parse_buildfile("")
        self.assertEqual(bf.files, [])
        bf = parse_buildfile("# only comments\n\n")
        self.assertEqual(bf.files, [])


class TestErrors(unittest.TestCase):
    def test_unbalanced_bracket(self):
        with self.assertRaises(ParseError):
            parse_buildfile("[uid=5 filename\n")

    def test_unterminated_inline(self):
        with self.assertRaises(ParseError):
            parse_buildfile(".bootstrap = {\n    startup-x86\n")

    def test_inline_content_on_brace_line(self):
        with self.assertRaises(ParseError):
            parse_buildfile(".bootstrap = { startup-x86\n}\n")

    def test_unterminated_quote(self):
        with self.assertRaises(ParseError):
            parse_buildfile('"unterminated\n')


if __name__ == "__main__":
    unittest.main()

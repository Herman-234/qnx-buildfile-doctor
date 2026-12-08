"""Tests for the mkifs buildfile validator (stdlib unittest only).

Run:  python3 -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from parser import parse_buildfile, parse_buildfile_file  # noqa: E402
from validator import (  # noqa: E402
    summarize,
    validate,
    validate_file,
    validate_text,
)


EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "examples")


def codes(diags, severity=None):
    """Diagnostic codes, optionally filtered by severity."""
    if severity is None:
        return [d["code"] for d in diags]
    return [d["code"] for d in diags if d["severity"] == severity]


def by_code(diags, code):
    return [d for d in diags if d["code"] == code]


def has_suggestion(diag):
    return bool(diag.get("suggestion"))


class TestCleanExamples(unittest.TestCase):
    def test_minimal_is_clean(self):
        diags = validate_file(os.path.join(EXAMPLES, "minimal-x86_64.bld"))
        self.assertEqual(diags, [], diags)

    def test_aarch64_is_clean(self):
        diags = validate_file(
            os.path.join(EXAMPLES, "aarch64-network.bld"))
        self.assertEqual(diags, [], diags)


class TestBrokenDemo(unittest.TestCase):
    def test_broken_demo_flags_everything(self):
        diags = validate_file(os.path.join(EXAMPLES, "broken-demo.bld"))
        found = codes(diags)
        for expected in ("split-attributes", "bootstrap-no-startup",
                         "bootstrap-no-procnto", "unknown-attribute",
                         "world-writable", "duplicate-target",
                         "missing-script"):
            self.assertIn(expected, found, found)
        # No info diagnostics here (no host files resolved).
        self.assertEqual(codes(diags, "info"), [])
        # Every diagnostic carries a suggestion.
        for diag in diags:
            self.assertTrue(has_suggestion(diag), diag)

    def test_broken_demo_summary(self):
        diags = validate_file(os.path.join(EXAMPLES, "broken-demo.bld"))
        counts = summarize(diags)
        self.assertGreaterEqual(counts["error"], 5)
        self.assertGreaterEqual(counts["warning"], 2)
        self.assertEqual(counts["total"], len(diags))


class TestSyntaxChecks(unittest.TestCase):
    def test_unknown_attribute(self):
        diags = validate_text("[frobnicate=1] foo\n")
        found = by_code(diags, "unknown-attribute")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "error")
        self.assertEqual(found[0]["line"], 1)

    def test_sign_on_value_attr(self):
        diags = validate_text("[+uid=5] foo\n")
        found = by_code(diags, "sign-on-value-attr")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "error")

    def test_bool_without_sign(self):
        diags = validate_text("[script] foo\n")
        found = by_code(diags, "bool-without-sign")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")

    def test_deprecated_code_attr(self):
        diags = validate_text("[code=foo] bar\n")
        found = by_code(diags, "deprecated-attribute")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")

    def test_duplicate_attribute(self):
        diags = validate_text("[uid=5 uid=6] foo\n")
        found = by_code(diags, "duplicate-attribute")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")

    def test_trailing_junk_surfaced(self):
        diags = validate_text("foo=bar baz\n")
        found = by_code(diags, "trailing-junk")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")

    def test_duplicate_section(self):
        text = (".bootstrap = {\n    startup-x86\n    procnto\n}\n"
                ".bootstrap = {\n    startup-x86\n    procnto\n}\n")
        diags = validate_text(text)
        found = by_code(diags, "duplicate-section")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "error")

    def test_empty_inline_bootstrap(self):
        diags = validate_text(".bootstrap = {\n}\n")
        found = by_code(diags, "empty-inline")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "error")


class TestSectionChecks(unittest.TestCase):
    GOOD_BOOTSTRAP = ("[virtual=x86_64,bios] .bootstrap = {\n"
                      "    startup-x86\n"
                      "    PATH=/proc/boot\n"
                      "    procnto-smp-instr\n"
                      "}\n")

    def test_missing_bootstrap(self):
        diags = validate_text("libc.so\n")
        found = by_code(diags, "missing-bootstrap")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "error")
        self.assertIsNone(found[0]["line"])

    def test_bootstrap_no_startup(self):
        diags = validate_text("[virtual=x86_64,bios] .bootstrap = {\n"
                              "    PATH=/proc/boot\n"
                              "    procnto\n"
                              "}\n")
        found = by_code(diags, "bootstrap-no-startup")
        self.assertEqual(len(found), 1)
        self.assertNotIn("bootstrap-no-procnto", codes(diags))

    def test_bootstrap_no_procnto(self):
        diags = validate_text("[virtual=x86_64,bios] .bootstrap = {\n"
                              "    startup-x86\n"
                              "    PATH=/proc/boot\n"
                              "}\n")
        found = by_code(diags, "bootstrap-no-procnto")
        self.assertEqual(len(found), 1)

    def test_bootstrap_no_path(self):
        diags = validate_text("[virtual=x86_64,bios] .bootstrap = {\n"
                              "    startup-x86\n"
                              "    procnto\n"
                              "}\n")
        found = by_code(diags, "bootstrap-no-path")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")

    def test_bootstrap_no_virtual(self):
        diags = validate_text(".bootstrap = {\n"
                              "    startup-x86\n"
                              "    PATH=/proc/boot\n"
                              "    procnto\n"
                              "}\n")
        found = by_code(diags, "bootstrap-no-virtual")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")

    def test_missing_script(self):
        diags = validate_text(self.GOOD_BOOTSTRAP + "libc.so\n")
        found = by_code(diags, "missing-script")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")

    def test_script_not_flagged(self):
        diags = validate_text(self.GOOD_BOOTSTRAP +
                              ".script = {\n"
                              "    devc-con -n9 &\n"
                              "    reopen /dev/con1\n"
                              "}\n")
        found = by_code(diags, "script-not-flagged")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "error")

    def test_script_no_devc(self):
        diags = validate_text(self.GOOD_BOOTSTRAP +
                              "[+script] .script = {\n"
                              "    reopen /dev/con1\n"
                              "    esh &\n"
                              "}\n")
        found = by_code(diags, "script-no-devc")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")
        self.assertEqual(by_code(diags, "script-no-reopen"), [])

    def test_script_no_reopen(self):
        diags = validate_text(self.GOOD_BOOTSTRAP +
                              "[+script] .script = {\n"
                              "    devc-con -n9 &\n"
                              "    esh &\n"
                              "}\n")
        found = by_code(diags, "script-no-reopen")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")

    def test_empty_image(self):
        diags = validate_text("")
        found = by_code(diags, "empty-image")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "error")

    def test_no_files_after_bootstrap(self):
        diags = validate_text(self.GOOD_BOOTSTRAP +
                              "[+script] .script = {\n"
                              "    devc-con -n9 &\n"
                              "    reopen /dev/con1\n"
                              "}\n")
        found = by_code(diags, "no-files-after-bootstrap")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")


class TestDuplicateTarget(unittest.TestCase):
    def test_duplicate_is_error(self):
        diags = validate_text("libc.so\nlibc.so\n")
        found = by_code(diags, "duplicate-target")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "error")
        self.assertIn("line 1", found[0]["message"])

    def test_dupignore_downgrades_to_warning(self):
        diags = validate_text("[+dupignore] libc.so\nlibc.so\n")
        found = by_code(diags, "duplicate-target")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")


class TestHostFiles(unittest.TestCase):
    def test_missing_host_file(self):
        with tempfile.TemporaryDirectory() as root:
            diags = validate_text("libc.so\n", host_root=root)
            found = by_code(diags, "missing-host-file")
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["severity"], "error")

    def test_present_host_file_is_clean(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "libc.so"), "wb") as handle:
                handle.write(b"x" * 100)
            diags = validate_text("libc.so\n", host_root=root)
            self.assertEqual(by_code(diags, "missing-host-file"), [])

    def test_optional_missing_host_file_ok(self):
        with tempfile.TemporaryDirectory() as root:
            diags = validate_text("[+optional] libc.so\n", host_root=root)
            self.assertEqual(by_code(diags, "missing-host-file"), [])

    def test_host_equals_target_mapping(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "ldqnx.so"), "wb") as handle:
                handle.write(b"x" * 10)
            diags = validate_text("/lib/ldqnx.so=ldqnx.so\n",
                                  host_root=root)
            self.assertEqual(by_code(diags, "missing-host-file"), [])

    def test_link_skips_host_check(self):
        with tempfile.TemporaryDirectory() as root:
            diags = validate_text("[type=link] /dev/console=/dev/ser1\n",
                                  host_root=root)
            self.assertEqual(by_code(diags, "missing-host-file"), [])

    def test_search_path_missing(self):
        with tempfile.TemporaryDirectory() as root:
            diags = validate_text("[search=/no/such/dir] foo\n",
                                  host_root=root)
            found = by_code(diags, "search-path-missing")
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["severity"], "warning")

    def test_checksum_without_host(self):
        diags = validate_text("[sha256=abc] foo = {\n    hello\n}\n")
        found = by_code(diags, "checksum-without-host")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")


class TestSecurity(unittest.TestCase):
    def test_world_writable(self):
        diags = validate_text("[perms=0777] secret.txt\n")
        found = by_code(diags, "world-writable")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "error")

    def test_strict_perms_clean(self):
        diags = validate_text("[perms=0644] secret.txt\n")
        self.assertEqual(by_code(diags, "world-writable"), [])

    def test_sticky_world_writable(self):
        diags = validate_text("[perms=0777]\nfoo\nbar\n")
        found = by_code(diags, "world-writable")
        self.assertEqual(len(found), 2)  # applies to both files

    def test_setuid_flagged(self):
        diags = validate_text("[perms=4755] su\n")
        found = by_code(diags, "setuid-setgid")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")
        self.assertIn("setuid", found[0]["message"])

    def test_setgid_flagged(self):
        diags = validate_text("[perms=2755] helper\n")
        found = by_code(diags, "setuid-setgid")
        self.assertEqual(len(found), 1)
        self.assertIn("setgid", found[0]["message"])

    def test_world_writable_dir(self):
        diags = validate_text("[dperms=0777] foo\n")
        found = by_code(diags, "world-writable-dir")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warning")


class TestSize(unittest.TestCase):
    def test_image_size_info(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "a.bin"), "wb") as handle:
                handle.write(b"x" * 1000)
            diags = validate_text("a.bin\n", host_root=root)
            found = by_code(diags, "image-size")
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["severity"], "info")
            self.assertIn("1000", found[0]["message"])

    def test_over_budget(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "a.bin"), "wb") as handle:
                handle.write(b"x" * 5000)
            diags = validate_text("a.bin\n", host_root=root,
                                  size_budget_bytes=1024)
            found = by_code(diags, "image-over-budget")
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["severity"], "warning")
            self.assertIn("estimate", found[0]["message"])

    def test_large_file(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "big.bin"), "wb") as handle:
                handle.write(b"x" * 2000)
            diags = validate_text("big.bin\n", host_root=root,
                                  large_file_bytes=1024)
            found = by_code(diags, "large-file")
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["severity"], "warning")

    def test_no_host_root_no_size_info(self):
        diags = validate_text("a.bin\n")
        self.assertEqual(by_code(diags, "image-size"), [])
        self.assertEqual(by_code(diags, "image-over-budget"), [])


class TestHelpers(unittest.TestCase):
    def test_validate_text_and_file_agree(self):
        text = open(os.path.join(EXAMPLES, "broken-demo.bld")).read()
        from_text = validate_text(text)
        from_file = validate_file(
            os.path.join(EXAMPLES, "broken-demo.bld"))
        self.assertEqual(codes(from_text), codes(from_file))

    def test_diagnostics_sorted_by_line_then_severity(self):
        diags = validate_file(os.path.join(EXAMPLES, "broken-demo.bld"))
        numbered = [d["line"] for d in diags if d["line"] is not None]
        self.assertEqual(numbered, sorted(numbered))
        # File-level diagnostics (no line) come after all numbered ones.
        tail = diags[len(numbered):]
        self.assertTrue(all(d["line"] is None for d in tail))

    def test_parse_buildfile_file_import(self):
        bf = parse_buildfile_file(
            os.path.join(EXAMPLES, "minimal-x86_64.bld"))
        self.assertEqual(len(bf.files), 7)


if __name__ == "__main__":
    unittest.main()

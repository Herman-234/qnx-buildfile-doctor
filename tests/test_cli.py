"""Tests for src/cli.py (check / fix / init) and the dashboard HTML."""

import io
import contextlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from cli import fix_text, main
from parser import parse_buildfile
from server import render_dashboard
from analyzer import analyze
from validator import summarize, validate

HERE = os.path.dirname(__file__)
EXAMPLES = os.path.join(HERE, "..", "examples")


def _run_cli(argv):
    """Run the CLI, capturing stdout/stderr; return (code, out, err)."""
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class TestCliCheck(unittest.TestCase):
    def test_check_minimal_exits_zero(self):
        code, out, _ = _run_cli(
            ["check", os.path.join(EXAMPLES, "minimal-x86_64.bld")])
        self.assertEqual(code, 0)
        self.assertIn("0 error(s)", out)

    def test_check_broken_exits_one(self):
        code, out, _ = _run_cli(
            ["check", os.path.join(EXAMPLES, "broken-demo.bld")])
        self.assertEqual(code, 1)
        self.assertIn("error(s)", out)

    def test_check_missing_file_exits_two(self):
        code, _, _ = _run_cli(["check", "/nonexistent/file.bld"])
        self.assertEqual(code, 2)

    def test_check_budget_flag_is_honored(self):
        # --budget must reach the validator: a 217-byte estimate must
        # trip image-over-budget against a 10-byte budget.
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "libc.so"), "w") as handle:
                handle.write("x" * 100)
            code, out, _ = _run_cli([
                "check", os.path.join(EXAMPLES, "minimal-x86_64.bld"),
                "--host-root", tmp, "--budget", "10"])
            self.assertIn("image-over-budget", out)


class TestCliFix(unittest.TestCase):
    def test_fix_merges_split_brackets(self):
        path = os.path.join(EXAMPLES, "broken-demo.bld")
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
        diags = validate(parse_buildfile(text))
        fixed, fixes = fix_text(text, diags)
        self.assertIn("[uid=5 gid=5] foo", fixed)
        # No non-comment line may still carry split brackets
        # (the header comment legitimately mentions the old form).
        code_lines = [line for line in fixed.split("\n")
                      if not line.lstrip().startswith("#")]
        self.assertNotIn("[uid=5] [gid=5]", "\n".join(code_lines))
        self.assertTrue(any("merged split" in desc for _, desc in fixes))
        # The fixed text must no longer carry the split diagnostic.
        remaining = validate(parse_buildfile(fixed))
        self.assertNotIn("split-attributes",
                         [d["code"] for d in remaining])
        # And it must still parse to the same file list.
        self.assertEqual(
            len(parse_buildfile(fixed).files),
            len(parse_buildfile(text).files))

    def test_fix_adds_script_flag(self):
        text = ("[virtual=x86_64,bios] .bootstrap = {\n"
                "    startup-x86\n"
                "    PATH=/proc/boot\n"
                "    procnto-smp-instr\n"
                "}\n"
                ".script = {\n"
                "    devc-con &\n"
                "    reopen /dev/con1\n"
                "}\n")
        diags = validate(parse_buildfile(text))
        self.assertIn("script-not-flagged",
                      [d["code"] for d in diags])
        fixed, fixes = fix_text(text, diags)
        self.assertIn("[+script]", fixed)
        self.assertTrue(any("script" in desc for _, desc in fixes))
        remaining = validate(parse_buildfile(fixed))
        self.assertNotIn("script-not-flagged",
                         [d["code"] for d in remaining])

    def test_fix_minimal_is_noop(self):
        path = os.path.join(EXAMPLES, "minimal-x86_64.bld")
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
        fixed, fixes = fix_text(
            text, validate(parse_buildfile(text)))
        self.assertEqual(fixed, text)
        self.assertEqual(fixes, [])

    def test_fix_cli_writes_output_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = os.path.join(tmp, "fixed.bld")
            code, _, err = _run_cli([
                "fix", os.path.join(EXAMPLES, "broken-demo.bld"),
                "-o", out_path])
            self.assertEqual(code, 0)
            self.assertTrue(os.path.exists(out_path))
            with open(out_path, "r", encoding="utf-8") as handle:
                self.assertIn("[uid=5 gid=5]", handle.read())
            self.assertIn("merged split", err)


class TestCliInit(unittest.TestCase):
    def test_init_stdout_validates_clean(self):
        code, out, _ = _run_cli(["init", "--target", "x86_64"])
        self.assertEqual(code, 0)
        counts = summarize(validate(parse_buildfile(out)))
        self.assertEqual(counts["error"], 0)

    def test_init_bad_target_exits_two(self):
        code, _, _ = _run_cli(["init", "--target", "mips"])
        self.assertEqual(code, 2)


class TestDashboardRender(unittest.TestCase):
    def test_dashboard_contains_all_sections(self):
        path = os.path.join(EXAMPLES, "aarch64-network.bld")
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
        buildfile = parse_buildfile(text)
        html = render_dashboard(analyze(buildfile),
                                validate(buildfile),
                                source_name="aarch64-network.bld")
        for marker in ("Validation report", "Image layout (treemap)",
                       "Directories", "Largest files", "All files",
                       "Boot sequence", "Analyze another buildfile",
                       "devc-ser8250", "aarch64-network.bld", "<svg"):
            self.assertIn(marker, html)

    def test_dashboard_escapes_hostile_text(self):
        buildfile = parse_buildfile(
            "[perms=0777] <script>alert(1)</script>\n")
        html = render_dashboard(analyze(buildfile),
                                validate(buildfile))
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)


if __name__ == "__main__":
    unittest.main()

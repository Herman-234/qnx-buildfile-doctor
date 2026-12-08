"""Tests for src/generator.py (starter buildfile templates)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from generator import TARGETS, generate, generate_to, list_targets
from parser import parse_buildfile
from validator import summarize, validate


class TestGenerator(unittest.TestCase):
    def test_list_targets(self):
        self.assertEqual(list_targets(),
                         ["aarch64le", "armv7", "x86_64"])
        self.assertEqual(set(TARGETS), {"x86_64", "aarch64le", "armv7"})

    def test_unknown_target_raises(self):
        with self.assertRaises(ValueError):
            generate("mips")

    def _check_template(self, target, startup):
        text = generate(target)
        buildfile = parse_buildfile(text)
        self.assertIsNotNone(buildfile.bootstrap)
        self.assertIsNotNone(buildfile.script)
        self.assertIn(startup, buildfile.bootstrap.inline)
        self.assertIn("procnto", buildfile.bootstrap.inline)
        self.assertIn("devc-", buildfile.script.inline)
        self.assertIn("reopen", buildfile.script.inline)
        counts = summarize(validate(buildfile))
        self.assertEqual(counts["error"], 0,
                         "template %s has errors: %s"
                         % (target, validate(buildfile)))
        return text

    def test_x86_64_template_validates_clean(self):
        self._check_template("x86_64", "startup-x86")

    def test_aarch64le_template_validates_clean(self):
        self._check_template("aarch64le", "startup-aarch64")

    def test_armv7_template_validates_clean(self):
        text = self._check_template("armv7", "startup-armv7")
        # The ARM template must warn that the startup program is
        # board-specific instead of silently inventing one.
        self.assertIn("startup-imx8", text)

    def test_templates_differ_per_target(self):
        texts = {t: generate(t) for t in list_targets()}
        self.assertEqual(len(set(texts.values())), 3)

    def test_generate_to_writes_identical_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "starter.bld")
            returned = generate_to("x86_64", path)
            self.assertEqual(returned, path)
            with open(path, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), generate("x86_64"))


if __name__ == "__main__":
    unittest.main()

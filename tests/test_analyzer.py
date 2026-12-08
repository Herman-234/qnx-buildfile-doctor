"""Tests for src/analyzer.py (IFS model + boot sequence)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from analyzer import analyze, analyze_text
from parser import parse_buildfile, parse_buildfile_file

HERE = os.path.dirname(__file__)
EXAMPLES = os.path.join(HERE, "..", "examples")


def _load(name):
    return parse_buildfile_file(os.path.join(EXAMPLES, name))


class TestAnalyzerBasics(unittest.TestCase):
    def test_minimal_file_count_and_sections(self):
        result = analyze(_load("minimal-x86_64.bld"))
        self.assertEqual(result["total_files"], 7)
        self.assertTrue(result["has_bootstrap"])
        self.assertTrue(result["has_script"])
        self.assertEqual(result["link_count"], 0)
        self.assertEqual(result["inline_count"], 2)

    def test_inline_sizes_are_exact(self):
        bf = _load("minimal-x86_64.bld")
        result = analyze(bf)
        boot = [f for f in result["files"] if f["is_bootstrap"]][0]
        self.assertEqual(boot["size"],
                         len(bf.bootstrap.inline.encode("utf-8")))
        self.assertEqual(boot["size_source"], "inline")
        script = [f for f in result["files"] if f["is_script"]][0]
        self.assertEqual(script["size"],
                         len(bf.script.inline.encode("utf-8")))
        self.assertEqual(script["size_source"], "inline")

    def test_unknown_host_sizes_without_host_root(self):
        result = analyze(_load("minimal-x86_64.bld"))
        libc = [f for f in result["files"]
                if f["target"] == "libc.so"][0]
        self.assertIsNone(libc["size"])
        self.assertEqual(libc["size_source"], "unknown")
        self.assertEqual(result["unknown_count"], 5)
        # Total only counts known (inline) sizes.
        self.assertEqual(result["total_size"],
                         sum(f["size"] for f in result["files"]
                             if f["size"] is not None))

    def test_host_sizes_resolved_under_host_root(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "libc.so"), "wb") as handle:
                handle.write(b"x" * 1234)
            with open(os.path.join(root, "esh"), "wb") as handle:
                handle.write(b"y" * 99)
            result = analyze(_load("minimal-x86_64.bld"),
                             host_root=root)
            libc = [f for f in result["files"]
                    if f["target"] == "libc.so"][0]
            self.assertEqual(libc["size"], 1234)
            self.assertEqual(libc["size_source"], "host")
            esh = [f for f in result["files"]
                   if f["target"] == "esh"][0]
            self.assertEqual(esh["size"], 99)
            # Still-unknown files remain unknown.
            self.assertEqual(result["unknown_count"], 3)

    def test_directory_totals(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "libc.so"), "wb") as handle:
                handle.write(b"x" * 100)
            result = analyze(_load("minimal-x86_64.bld"),
                             host_root=root)
            root_dir = result["directories"]["/"]
            self.assertEqual(root_dir["file_count"], 4)
            self.assertEqual(root_dir["known_size"], 100)
            self.assertEqual(root_dir["unknown_count"], 3)
            boot_dir = result["directories"]["/proc/boot"]
            self.assertEqual(boot_dir["file_count"], 2)
            self.assertEqual(boot_dir["unknown_count"], 0)

    def test_largest_is_sorted_descending(self):
        with tempfile.TemporaryDirectory() as root:
            for name, size in (("libc.so", 500), ("esh", 900),
                               ("devc-con", 100)):
                with open(os.path.join(root, name), "wb") as handle:
                    handle.write(b"x" * size)
            result = analyze(_load("minimal-x86_64.bld"),
                             host_root=root)
            largest = result["largest"]
            sizes = [f["size"] for f in largest]
            self.assertEqual(sizes, sorted(sizes, reverse=True))
            self.assertEqual(largest[0]["target"], "esh")
            self.assertEqual(largest[0]["size"], 900)

    def test_aarch64_counts_and_links(self):
        result = analyze(_load("aarch64-network.bld"))
        self.assertEqual(result["total_files"], 13)
        self.assertEqual(result["link_count"], 2)
        links = [f for f in result["files"] if f["is_link"]]
        self.assertEqual({f["target"] for f in links},
                         {"/dev/console", "/tmp"})


class TestBootSequence(unittest.TestCase):
    def test_minimal_boot_sequence(self):
        result = analyze(_load("minimal-x86_64.bld"))
        seq = result["boot_sequence"]
        self.assertEqual(len(seq), 3)
        self.assertEqual(seq[0]["command"], "devc-con")
        self.assertEqual(seq[0]["args"], "-n9")
        self.assertTrue(seq[0]["background"])
        self.assertEqual(seq[1]["command"], "reopen")
        self.assertEqual(seq[1]["args"], "/dev/con1")
        self.assertFalse(seq[1]["background"])
        self.assertEqual(seq[2]["command"], "esh")
        self.assertTrue(seq[2]["background"])
        self.assertEqual([s["index"] for s in seq], [1, 2, 3])

    def test_aarch64_boot_sequence(self):
        result = analyze(_load("aarch64-network.bld"))
        seq = result["boot_sequence"]
        self.assertEqual(len(seq), 5)
        self.assertEqual(seq[0]["command"], "devc-ser8250")
        self.assertTrue(seq[0]["background"])
        self.assertEqual(seq[2]["command"], "io-pkt-v6-hc")
        self.assertEqual(seq[3]["command"], "ifconfig")
        self.assertEqual(seq[4]["command"], "esh")

    def test_no_script_means_empty_sequence(self):
        result = analyze(_load("broken-demo.bld"))
        self.assertEqual(result["boot_sequence"], [])
        self.assertFalse(result["has_script"])

    def test_script_comments_and_blank_lines_skipped(self):
        text = ("[+script] .script = {\n"
                "    # a comment line\n"
                "\n"
                "    devc-con &\n"
                "    reopen /dev/con1 # trailing comment\n"
                "}\n")
        result = analyze_text(text)
        seq = result["boot_sequence"]
        self.assertEqual(len(seq), 2)
        self.assertEqual(seq[0]["command"], "devc-con")
        self.assertEqual(seq[1]["command"], "reopen")
        self.assertEqual(seq[1]["args"], "/dev/con1")


if __name__ == "__main__":
    unittest.main()

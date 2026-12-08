"""Validator for QNX mkifs (QNX 8.0) buildfiles.

Runs 30 static checks over a parsed buildfile (see src/parser.py),
grouped as syntax, semantics, security, and image-size estimation.
Pure Python stdlib. It does NOT run mkifs and does NOT need QNX,
the SDP, or QEMU.

Every diagnostic is a dict:
    {"code": str, "severity": "error" | "warning" | "info",
     "message": str, "line": int | None, "suggestion": str}

Usage:
    from parser import parse_buildfile
    from validator import validate
    bf = parse_buildfile(text)
    diags = validate(bf, host_root="/path/to/host",
                     size_budget_bytes=16 * 1024 * 1024)
"""

import os
import re

try:  # package import (src.validator)
    from .attributes import is_known_attribute
    from .parser import FileEntry, StickyAttribute
except ImportError:  # top-level import (src/ on sys.path)
    from attributes import is_known_attribute
    from parser import FileEntry, StickyAttribute


SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}

DEFAULT_SIZE_BUDGET_BYTES = 16 * 1024 * 1024
DEFAULT_LARGE_FILE_BYTES = 8 * 1024 * 1024

#: All check codes, with default severity and a one-line title.
CHECKS = [
    # Syntax
    ("split-attributes", "warning",
     "Attributes split across several bracket groups"),
    ("trailing-junk", "warning",
     "Unexpected text after the host path"),
    ("duplicate-attribute", "warning",
     "Same attribute named twice on one line"),
    ("sign-on-value-attr", "error",
     "A +/- sign on a value or bare attribute"),
    ("bool-without-sign", "warning",
     "Boolean attribute written without + or -"),
    ("unknown-attribute", "error",
     "Attribute not in the QNX 8.0 mkifs reference"),
    ("deprecated-attribute", "warning",
     "Attribute from an older QNX release"),
    ("empty-inline", "error",
     "Inline file with no content"),
    ("duplicate-section", "error",
     "More than one .bootstrap or .script section"),
    # Semantics
    ("empty-image", "error", "Buildfile lists no files at all"),
    ("missing-bootstrap", "error", "No .bootstrap section"),
    ("bootstrap-no-startup", "error",
     ".bootstrap has no startup-* program"),
    ("bootstrap-no-procnto", "error",
     ".bootstrap has no procnto kernel"),
    ("bootstrap-no-path", "warning",
     ".bootstrap sets no PATH"),
    ("bootstrap-no-virtual", "warning",
     ".bootstrap has no virtual= boot spec"),
    ("missing-script", "warning", "No .script section"),
    ("script-not-flagged", "error",
     ".script entry without the [+script] attribute"),
    ("script-no-devc", "warning",
     ".script starts no devc-* console driver"),
    ("script-no-reopen", "warning",
     ".script never reopens a console"),
    ("duplicate-target", "error",
     "Same target path listed twice"),
    ("no-files-after-bootstrap", "warning",
     "Image has no files besides .bootstrap/.script"),
    ("missing-host-file", "error",
     "Host file does not exist"),
    ("search-path-missing", "warning",
     "A search= path does not exist"),
    ("checksum-without-host", "warning",
     "sha256/sha512 given but there is no host file to check"),
    # Security
    ("world-writable", "error",
     "File is world-writable in the image"),
    ("world-writable-dir", "warning",
     "Directories created by the entry are world-writable"),
    ("setuid-setgid", "warning",
     "File carries setuid or setgid bits in the image"),
    # Size
    ("image-size", "info", "Estimated image size"),
    ("image-over-budget", "warning",
     "Estimated image size exceeds the budget"),
    ("large-file", "warning",
     "A single file is unusually large for an image"),
]


def _parse_perms(value):
    """Parse an octal perms value (e.g. '0644'); return int or None."""
    if value is None:
        return None
    try:
        return int(str(value).strip(), 8)
    except (TypeError, ValueError):
        return None


def _diag(code, severity, message, line=None, suggestion=""):
    return {"code": code, "severity": severity, "message": message,
            "line": line, "suggestion": suggestion}


class _Validator:
    """Runs all checks over one parsed Buildfile."""

    def __init__(self, buildfile, host_root=None,
                 size_budget_bytes=DEFAULT_SIZE_BUDGET_BYTES,
                 large_file_bytes=DEFAULT_LARGE_FILE_BYTES):
        self.bf = buildfile
        self.host_root = host_root
        self.size_budget_bytes = size_budget_bytes
        self.large_file_bytes = large_file_bytes
        self.diags = []
        self._sizes = {}  # id(entry) -> (size_bytes or None, resolved bool)

    # -- public ---------------------------------------------------------

    def run(self):
        self._check_parser_diagnostics()
        self._check_attribute_lists()
        self._check_sections()
        self._check_duplicates()
        self._check_host_files()
        self._check_checksums()
        self._check_security()
        self._check_size()
        self.diags.sort(key=lambda d: (
            d["line"] is None,
            d["line"] if d["line"] is not None else 0,
            SEVERITY_RANK[d["severity"]],
            d["code"],
        ))
        return self.diags

    # -- helpers ----------------------------------------------------------

    def _add(self, code, severity, message, line=None, suggestion=""):
        self.diags.append(_diag(code, severity, message, line, suggestion))

    def _effective(self, entry, name):
        """Effective value of attribute `name` on a FileEntry, or None."""
        for attr in entry.effective_attributes:
            if attr.name == name:
                return attr
        return None

    def _has_effective(self, entry, name):
        return self._effective(entry, name) is not None

    def _resolve_host(self, host_path):
        """Resolve a host path under host_root; None when no host_root."""
        if self.host_root is None or not host_path:
            return None
        return os.path.join(self.host_root, host_path.lstrip("/"))

    def _host_size(self, entry):
        """(size_bytes or None, resolved bool) for one file entry."""
        key = id(entry)
        if key in self._sizes:
            return self._sizes[key]
        size = None
        resolved = False
        if entry.inline is not None:
            size = len(entry.inline.encode("utf-8"))
            resolved = True
        else:
            host_path = entry.host if entry.host is not None \
                else entry.target
            full = self._resolve_host(host_path)
            if full is not None and os.path.isfile(full):
                size = os.path.getsize(full)
                resolved = True
        self._sizes[key] = (size, resolved)
        return self._sizes[key]

    # -- syntax -----------------------------------------------------------

    def _check_parser_diagnostics(self):
        """Surface the parser's soft diagnostics with a suggestion."""
        suggestions = {
            "split-attributes": "Combine the attributes in one pair of "
                                "brackets, e.g. [uid=5 gid=5].",
            "trailing-junk": "Remove the unexpected text after the host "
                            "path, or put it in a comment.",
        }
        for diag in self.bf.diagnostics:
            self._add(diag["code"], diag["severity"], diag["message"],
                      line=diag.get("line"),
                      suggestion=suggestions.get(diag["code"], ""))

    def _check_attribute_lists(self):
        """Check every attribute at its definition site."""
        for entry in self.bf.entries:
            if isinstance(entry, FileEntry):
                attrs = entry.attributes
                line = entry.line
            elif isinstance(entry, StickyAttribute):
                attrs = entry.attributes
                line = entry.line
            else:
                continue
            seen = {}
            for attr in attrs:
                attr_line = attr.line if attr.line is not None else line
                if not is_known_attribute(attr.name):
                    self._add("unknown-attribute", "error",
                              "Unknown attribute '%s'." % attr.name,
                              line=attr_line,
                              suggestion="Remove it, or check the QNX 8.0 "
                                         "mkifs reference for the correct "
                                         "spelling.")
                elif attr.name == "code":
                    self._add("deprecated-attribute", "warning",
                              "Attribute 'code' is from an older QNX "
                              "release.",
                              line=attr_line,
                              suggestion="Check whether a current QNX 8.0 "
                                         "attribute covers the same need.")
                if attr.sign is not None and attr.kind in ("value", "bare"):
                    self._add("sign-on-value-attr", "error",
                              "Attribute '%s' carries a '%s' sign, but it "
                              "takes a value, not a +/- sign."
                              % (attr.name, attr.sign),
                              line=attr_line,
                              suggestion="Write it as %s=%s (no sign)."
                                         % (attr.name,
                                            attr.value or "value"))
                if attr.kind == "bool" and attr.sign is None:
                    self._add("bool-without-sign", "warning",
                              "Boolean attribute '%s' written without + or -."
                              % attr.name,
                              line=attr_line,
                              suggestion="Write it as +%s or -%s."
                                         % (attr.name, attr.name))
                if attr.name in seen:
                    self._add("duplicate-attribute", "warning",
                              "Attribute '%s' is given twice on the same "
                              "line." % attr.name,
                              line=attr_line,
                              suggestion="Keep only one occurrence.")
                else:
                    seen[attr.name] = attr

    # -- sections ---------------------------------------------------------

    def _check_sections(self):
        files = self.bf.files
        if not files:
            self._add("empty-image", "error",
                      "Buildfile lists no files at all.",
                      suggestion="Add a .bootstrap section, a .script "
                                 "section, and the files the image needs.")
            return
        boot_entries = [f for f in files if f.is_bootstrap]
        script_entries = [f for f in files if f.is_script]
        if len(boot_entries) > 1:
            for extra in boot_entries[1:]:
                self._add("duplicate-section", "error",
                          "A second .bootstrap section.",
                          line=extra.line,
                          suggestion="Keep only one .bootstrap section.")
        if len(script_entries) > 1:
            for extra in script_entries[1:]:
                self._add("duplicate-section", "error",
                          "A second .script section.",
                          line=extra.line,
                          suggestion="Keep only one .script section.")
        if not boot_entries:
            self._add("missing-bootstrap", "error",
                      "No .bootstrap section; the image cannot boot.",
                      suggestion="Add a .bootstrap section with a "
                                 "startup-* program and procnto.")
        else:
            boot = boot_entries[0]
            content = boot.inline or ""
            if boot.inline is None:
                self._add("bootstrap-no-startup", "error",
                          ".bootstrap is not an inline file, so no startup "
                          "program is defined.",
                          line=boot.line,
                          suggestion="Write .bootstrap as an inline file "
                                     "(.bootstrap = { ... }).")
                self._add("bootstrap-no-procnto", "error",
                          ".bootstrap is not an inline file, so no procnto "
                          "kernel is defined.",
                          line=boot.line,
                          suggestion="Write .bootstrap as an inline file "
                                     "(.bootstrap = { ... }).")
            else:
                if not content.strip():
                    self._add("empty-inline", "error",
                              ".bootstrap inline file is empty.",
                              line=boot.line,
                              suggestion="Add a startup-* program, PATH, "
                                         "and procnto to .bootstrap.")
                if not re.search(r"startup-\S+", content):
                    self._add("bootstrap-no-startup", "error",
                              ".bootstrap has no startup-* program.",
                              line=boot.line,
                              suggestion="Add the startup program for the "
                                         "target, e.g. startup-x86 or "
                                         "startup-aarch64.")
                if not re.search(r"procnto", content):
                    self._add("bootstrap-no-procnto", "error",
                              ".bootstrap has no procnto kernel.",
                              line=boot.line,
                              suggestion="Add procnto (e.g. "
                                         "procnto-smp-instr) to .bootstrap.")
                if "PATH=" not in content:
                    self._add("bootstrap-no-path", "warning",
                              ".bootstrap sets no PATH.",
                              line=boot.line,
                              suggestion="Set PATH in .bootstrap, e.g. "
                                         "PATH=/proc/boot.")
            if not self._has_effective(boot, "virtual"):
                self._add("bootstrap-no-virtual", "warning",
                          ".bootstrap has no virtual= boot spec.",
                          line=boot.line,
                          suggestion="Add virtual= for the target, e.g. "
                                     "virtual=x86_64,bios.")
        if not script_entries:
            self._add("missing-script", "warning",
                      "No .script section; the image boots but runs no "
                      "startup script.",
                      suggestion="Add a [+script] .script section that "
                                 "starts a console driver and a shell.")
        else:
            script = script_entries[0]
            script_attr = self._effective(script, "script")
            if script_attr is None or script_attr.sign != "+":
                self._add("script-not-flagged", "error",
                          ".script entry is missing the [+script] "
                          "attribute.",
                          line=script.line,
                          suggestion="Write the .script line as "
                                     "[+script] .script = { ... }.")
            content = script.inline or ""
            if script.inline is not None and not content.strip():
                self._add("empty-inline", "error",
                          ".script inline file is empty.",
                          line=script.line,
                          suggestion="Add console startup commands to "
                                     ".script.")
            if content and not re.search(r"devc-\S+", content):
                self._add("script-no-devc", "warning",
                          ".script starts no devc-* console driver.",
                          line=script.line,
                          suggestion="Start a console driver in .script, "
                                     "e.g. 'devc-con -n9 &'.")
            if content and "reopen" not in content:
                self._add("script-no-reopen", "warning",
                          ".script never reopens a console.",
                          line=script.line,
                          suggestion="Add 'reopen /dev/con1' (or the "
                                     "target console) to .script.")
        others = [f for f in files
                  if not f.is_bootstrap and not f.is_script]
        if files and not others:
            self._add("no-files-after-bootstrap", "warning",
                      "Image has no files besides .bootstrap/.script.",
                      suggestion="Add the binaries and libraries the "
                                 "image needs (libc.so, drivers, shell).")
        for entry in others:
            if entry.inline is not None and not entry.inline.strip():
                self._add("empty-inline", "warning",
                          "Inline file '%s' is empty." % entry.target,
                          line=entry.line,
                          suggestion="Remove the entry or add its content.")

    # -- duplicates ---------------------------------------------------------

    def _check_duplicates(self):
        seen = {}
        for entry in self.bf.files:
            target = entry.target
            if target in seen:
                dupignore = self._has_effective(entry, "dupignore") or \
                    self._has_effective(seen[target], "dupignore")
                if dupignore:
                    self._add("duplicate-target", "warning",
                              "Target '%s' is listed twice (first at line "
                              "%d); +dupignore is set, so mkifs keeps the "
                              "first." % (target, seen[target].line),
                              line=entry.line,
                              suggestion="Remove the duplicate entry, or "
                                         "keep +dupignore if the duplicate "
                                         "is intentional.")
                else:
                    self._add("duplicate-target", "error",
                              "Target '%s' is listed twice (first at line "
                              "%d)." % (target, seen[target].line),
                              line=entry.line,
                              suggestion="Remove one of the entries, or add "
                                         "[+dupignore] if the duplicate is "
                                         "intentional.")
            else:
                seen[target] = entry

    # -- host files ---------------------------------------------------------

    def _check_host_files(self):
        if self.host_root is None:
            return
        for entry in self.bf.files:
            if entry.is_bootstrap or entry.is_script:
                if entry.inline is not None:
                    continue
            if entry.is_link:
                continue  # link target is a device path, not a host file
            host_path = entry.host if entry.host is not None \
                else entry.target
            full = self._resolve_host(host_path)
            if full is not None and not os.path.exists(full):
                optional = self._effective(entry, "optional")
                if optional is not None and optional.sign == "+":
                    continue  # [+optional] files may be missing
                self._add("missing-host-file", "error",
                          "Host file '%s' does not exist under '%s'."
                          % (host_path, self.host_root),
                          line=entry.line,
                          suggestion="Add the file, fix the path, or mark "
                                     "the entry [+optional] if it may be "
                                     "absent.")
            # search= paths must exist too.
            search = self._effective(entry, "search")
            if search is not None and search.value:
                for path in search.value.split(":"):
                    path = path.strip()
                    if not path:
                        continue
                    full_path = self._resolve_host(path)
                    if full_path is not None and \
                            not os.path.exists(full_path):
                        self._add("search-path-missing", "warning",
                                  "Search path '%s' does not exist."
                                  % path,
                                  line=entry.line,
                                  suggestion="Fix the search= path or "
                                             "remove it.")

    # -- security -----------------------------------------------------------

    def _check_security(self):
        for entry in self.bf.files:
            perms = self._effective(entry, "perms")
            mode = _parse_perms(perms.value) if perms is not None else None
            if mode is not None:
                if mode & 0o002:
                    self._add("world-writable", "error",
                              "File '%s' is world-writable in the image "
                              "(perms=%s)." % (entry.target, perms.value),
                              line=entry.line,
                              suggestion="Use a stricter mode, e.g. "
                                         "perms=0644 (or 0755 for an "
                                         "executable).")
                if mode & 0o6000:
                    bits = []
                    if mode & 0o4000:
                        bits.append("setuid")
                    if mode & 0o2000:
                        bits.append("setgid")
                    self._add("setuid-setgid", "warning",
                              "File '%s' carries %s bits in the image "
                              "(perms=%s)." % (entry.target,
                                               " and ".join(bits),
                                               perms.value),
                              line=entry.line,
                              suggestion="Drop the setuid/setgid bits "
                                         "unless the program genuinely "
                                         "needs them.")
            dperms = self._effective(entry, "dperms")
            dmode = _parse_perms(dperms.value) \
                if dperms is not None else None
            if dmode is not None and dmode & 0o002:
                self._add("world-writable-dir", "warning",
                          "Directories created by '%s' are world-writable "
                          "(dperms=%s)." % (entry.target, dperms.value),
                          line=entry.line,
                          suggestion="Use a stricter dperms value, e.g. "
                                     "dperms=0755.")

    # -- size ---------------------------------------------------------------

    def _check_size(self):
        # Size estimation is only meaningful when host files can be
        # resolved; inline content alone is a misleading fraction of a
        # real image, so skip the size checks without a host root.
        if self.host_root is None:
            return
        total = 0
        resolved_any = False
        for entry in self.bf.files:
            size, resolved = self._host_size(entry)
            if resolved:
                resolved_any = True
                total += size or 0
            if size is not None and size > self.large_file_bytes:
                self._add("large-file", "warning",
                          "File '%s' is %d bytes, unusually large for an "
                          "image." % (entry.target, size),
                          line=entry.line,
                          suggestion="Check whether the file can be "
                                     "stripped, compressed (+compress), or "
                                     "left out of the image.")
        if not resolved_any:
            return
        note = "estimate from host file sizes"
        self._add("image-size", "info",
                  "Estimated image size is %d bytes (%s)."
                  % (total, note),
                  suggestion="Compare with the flash/RAM budget of the "
                             "target board.")
        if total > self.size_budget_bytes:
            self._add("image-over-budget", "warning",
                      "Estimated image size %d bytes exceeds the budget "
                      "of %d bytes (%s)." % (total,
                                             self.size_budget_bytes, note),
                      suggestion="Drop or compress large files, or raise "
                                 "the budget if the target really has more "
                                 "flash/RAM.")

    def _check_checksums(self):
        # sha256/sha512 only make sense with a host file to check.
        for entry in self.bf.files:
            if entry.host is not None or entry.inline is None:
                continue
            for name in ("sha256", "sha512"):
                if self._has_effective(entry, name):
                    self._add("checksum-without-host", "warning",
                              "Attribute %s is set on an inline file, so "
                              "there is no host file to check it against."
                              % name,
                              line=entry.line,
                              suggestion="Remove %s, or give the entry a "
                                         "host file." % name)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def validate(buildfile, host_root=None,
             size_budget_bytes=DEFAULT_SIZE_BUDGET_BYTES,
             large_file_bytes=DEFAULT_LARGE_FILE_BYTES):
    """Validate a parsed Buildfile; return a list of diagnostics."""
    return _Validator(buildfile, host_root=host_root,
                      size_budget_bytes=size_budget_bytes,
                      large_file_bytes=large_file_bytes).run()


def validate_text(text, source_name=None, **kwargs):
    """Parse buildfile text and validate it; return diagnostics."""
    from parser import parse_buildfile
    return validate(parse_buildfile(text, source_name=source_name),
                    **kwargs)


def validate_file(path, **kwargs):
    """Parse a buildfile from disk and validate it; return diagnostics."""
    from parser import parse_buildfile_file
    return validate(parse_buildfile_file(path), **kwargs)


def summarize(diagnostics):
    """Count diagnostics by severity: {'error': n, 'warning': n, ...}."""
    counts = {"error": 0, "warning": 0, "info": 0, "total": 0}
    for diag in diagnostics:
        counts[diag["severity"]] = counts.get(diag["severity"], 0) + 1
        counts["total"] += 1
    return counts


if __name__ == "__main__":
    import argparse

    arg_parser = argparse.ArgumentParser(
        description="Validate a QNX mkifs buildfile.")
    arg_parser.add_argument("buildfile", help="buildfile to validate")
    arg_parser.add_argument("--host-root", default=None,
                            help="host directory to resolve files against")
    arg_parser.add_argument("--budget", type=int,
                            default=DEFAULT_SIZE_BUDGET_BYTES,
                            help="image size budget in bytes")
    args = arg_parser.parse_args()
    diags = validate_file(args.buildfile, host_root=args.host_root,
                          size_budget_bytes=args.budget)
    for diag in diags:
        line = "line %d" % diag["line"] if diag["line"] else "file"
        print("%s %s [%s]: %s" % (diag["severity"].upper(), line,
                                  diag["code"], diag["message"]))
        if diag["suggestion"]:
            print("    suggestion: %s" % diag["suggestion"])
    counts = summarize(diags)
    print("%d error(s), %d warning(s), %d info"
          % (counts["error"], counts["warning"], counts["info"]))
    raise SystemExit(1 if counts["error"] else 0)

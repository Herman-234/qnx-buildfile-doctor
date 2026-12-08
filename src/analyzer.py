"""Analyzer for QNX mkifs (QNX 8.0) buildfiles: IFS model + boot order.

Builds on the parser AST (see src/parser.py). Pure Python stdlib.
It does NOT run mkifs and does NOT need QNX, the SDP, or QEMU.

Sizes are exact when the host file exists under host_root, or when
the file is inline (its stored content is the inline text). When
neither is true the size is unknown (None) and flagged as such;
nothing is guessed.

Public API:
    analyze(buildfile, host_root=None) -> dict with keys:
        files:        list of file dicts (target, host, inline, size,
                      size_source "host"|"inline"|"unknown", line,
                      is_link, is_bootstrap, is_script, directory)
        total_size:   sum of known sizes in bytes
        known_size:   same as total_size (kept for clarity)
        unknown_count: files whose size is unknown
        total_files / link_count / inline_count
        directories:  {dir: {total_size, known_size, file_count,
                             unknown_count}}
        largest:      files with known size, biggest first (top 10)
        boot_sequence: ordered steps from .script, each
                      {index, command, args, background, raw,
                       script_line}
        has_bootstrap / has_script
"""

import os
import re

try:  # package import (src.analyzer)
    from .parser import FileEntry
except ImportError:  # top-level import (src/ on sys.path)
    from parser import FileEntry


def _resolve_size(entry, host_root):
    """(size_bytes or None, source) for one file entry."""
    if entry.inline is not None:
        return len(entry.inline.encode("utf-8")), "inline"
    host_path = entry.host if entry.host is not None else entry.target
    if host_root is not None and host_path:
        full = os.path.join(host_root, host_path.lstrip("/"))
        if os.path.isfile(full):
            return os.path.getsize(full), "host"
    return None, "unknown"


def _directory_of(target):
    """Directory part of a target path ('/' for top-level files)."""
    if target in (".bootstrap", ".script"):
        return "/proc/boot"
    parent = os.path.dirname(target)
    return parent if parent else "/"


_COMMENT_RE = re.compile(r"(^|\s)#")


def _strip_script_comment(line):
    """Remove a '#' comment from one .script line (same rule as mkifs:
    '#' starts a comment at line start or after whitespace)."""
    match = _COMMENT_RE.search(line)
    if match:
        return line[:match.start()].rstrip()
    return line


def _parse_boot_sequence(script_entry):
    """Parse the .script inline content into ordered boot steps."""
    steps = []
    if script_entry is None or script_entry.inline is None:
        return steps
    for number, raw_line in enumerate(
            script_entry.inline.split("\n"), start=1):
        text = _strip_script_comment(raw_line).strip()
        if not text:
            continue
        # A leading [+attr] group inside .script is an attribute
        # marker, not part of the command (e.g. "[+session] esh &").
        while text.startswith("["):
            close = text.find("]")
            if close == -1:
                break
            text = text[close + 1:].strip()
        if not text:
            continue
        background = text.endswith("&")
        if background:
            text = text[:-1].strip()
        parts = text.split(None, 1)
        command = parts[0] if parts else ""
        args = parts[1] if len(parts) > 1 else ""
        steps.append({
            "index": len(steps) + 1,
            "command": command,
            "args": args,
            "background": background,
            "raw": raw_line.strip(),
            "script_line": number,
        })
    return steps


def analyze(buildfile, host_root=None):
    """Analyze a parsed Buildfile; return the IFS model dict."""
    files = []
    directories = {}
    total_size = 0
    unknown_count = 0
    link_count = 0
    inline_count = 0

    for entry in buildfile.files:
        size, source = _resolve_size(entry, host_root)
        if size is not None:
            total_size += size
        else:
            unknown_count += 1
        if entry.is_link:
            link_count += 1
        if entry.inline is not None:
            inline_count += 1
        directory = _directory_of(entry.target)
        info = {
            "target": entry.target,
            "host": entry.host,
            "inline": entry.inline is not None,
            "size": size,
            "size_source": source,
            "line": entry.line,
            "is_link": entry.is_link,
            "is_bootstrap": entry.is_bootstrap,
            "is_script": entry.is_script,
            "directory": directory,
        }
        files.append(info)
        bucket = directories.setdefault(directory, {
            "total_size": 0, "known_size": 0,
            "file_count": 0, "unknown_count": 0,
        })
        bucket["file_count"] += 1
        if size is not None:
            bucket["total_size"] += size
            bucket["known_size"] += size
        else:
            bucket["unknown_count"] += 1

    known = [f for f in files if f["size"] is not None]
    known.sort(key=lambda f: f["size"], reverse=True)

    return {
        "files": files,
        "total_size": total_size,
        "known_size": total_size,
        "unknown_count": unknown_count,
        "total_files": len(files),
        "link_count": link_count,
        "inline_count": inline_count,
        "directories": directories,
        "largest": known[:10],
        "boot_sequence": _parse_boot_sequence(buildfile.script),
        "has_bootstrap": buildfile.bootstrap is not None,
        "has_script": buildfile.script is not None,
    }


def analyze_text(text, source_name=None, host_root=None):
    """Parse buildfile text and analyze it."""
    from parser import parse_buildfile
    return analyze(parse_buildfile(text, source_name=source_name),
                   host_root=host_root)


def analyze_file(path, host_root=None):
    """Parse a buildfile from disk and analyze it."""
    from parser import parse_buildfile_file
    return analyze(parse_buildfile_file(path), host_root=host_root)

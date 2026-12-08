"""Command line for QNX Buildfile Doctor (stdlib only).

    qnx-doctor check FILE [--host-root DIR] [--budget BYTES]
    qnx-doctor visualize FILE [--host-root DIR] [--port N]
    qnx-doctor fix FILE [-o OUTPUT]
    qnx-doctor init --target ARCH [-o OUTPUT]

`fix` only applies safe, mechanical corrections that the validator
itself flags: merging split attribute brackets ([uid=5] [gid=5] ->
[uid=5 gid=5]) and adding the missing [+script] flag to .script.
It patches the original text lines and leaves everything else
byte-identical; it never invents content.
"""

import argparse
import re
import sys

try:  # package import (src.cli)
    from .analyzer import analyze
    from .generator import generate, list_targets
    from .parser import ParseError, parse_buildfile, parse_buildfile_file
    from .server import DEFAULT_PORT, serve
    from .validator import DEFAULT_SIZE_BUDGET_BYTES, summarize, validate
except ImportError:  # top-level import (src/ on sys.path)
    from analyzer import analyze
    from generator import generate, list_targets
    from parser import ParseError, parse_buildfile, parse_buildfile_file
    from server import DEFAULT_PORT, serve
    from validator import DEFAULT_SIZE_BUDGET_BYTES, summarize, validate


# ---------------------------------------------------------------------------
# Safe auto-fix (line-based text patching)
# ---------------------------------------------------------------------------

_LEADING_GROUPS_RE = re.compile(r"^(\s*)((?:\[[^\]]*\]\s*)+)(.*)$")
_GROUP_RE = re.compile(r"\[([^\]]*)\]")


def _merge_split_groups(line):
    """Merge leading [a] [b] groups into one [a b]; (new_line, changed).

    Skips the line when a group contains a nested '[' (e.g. linker=),
    because the simple bracket scan cannot merge those safely.
    """
    match = _LEADING_GROUPS_RE.match(line)
    if not match:
        return line, False
    groups = _GROUP_RE.findall(match.group(2))
    if len(groups) < 2:
        return line, False
    if any("[" in g or "]" in g for g in groups):
        return line, False
    merged = "[" + " ".join(g.strip() for g in groups if g.strip()) + "]"
    rest = match.group(3)
    return match.group(1) + merged + (" " + rest if rest else ""), True


def _ensure_script_flag(line):
    """Make sure a .script line carries [+script]; (new_line, changed)."""
    match = re.match(r"^(\s*)\[(.*?)\](.*)$", line)
    if match:
        inner = match.group(2)
        tokens = inner.split()
        for i, token in enumerate(tokens):
            base = token.lstrip("?").lstrip("+-")
            if base == "script":
                if token.lstrip("?").startswith("+"):
                    return line, False
                tokens[i] = ("?" if token.startswith("?") else "") \
                    + "+script"
                return (match.group(1) + "[" + " ".join(tokens) + "]"
                        + match.group(3)), True
        return (match.group(1) + "[" + inner + " +script]"
                + match.group(3)), True
    return "[+script] " + line, True


def fix_text(text, diagnostics):
    """Apply safe fixes for the diagnostics that support them.

    Returns (new_text, fixes) where fixes is a list of
    (line_no, description).
    """
    lines = text.split("\n")
    fixes = []

    def patch(line_no, fn, description):
        idx = line_no - 1
        if 0 <= idx < len(lines):
            new_line, changed = fn(lines[idx])
            if changed:
                lines[idx] = new_line
                fixes.append((line_no, description))

    for diag in diagnostics:
        line_no = diag.get("line")
        if not line_no:
            continue
        if diag["code"] == "split-attributes":
            patch(line_no, _merge_split_groups,
                  "merged split attribute brackets into one group")
        elif diag["code"] == "script-not-flagged":
            patch(line_no, _ensure_script_flag,
                  "added missing [+script] flag to .script")
    return "\n".join(lines), fixes


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------


def _load(path, host_root=None, size_budget_bytes=None):
    try:
        buildfile = parse_buildfile_file(path)
    except (ParseError, OSError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return None, None
    kwargs = {"host_root": host_root}
    if size_budget_bytes is not None:
        kwargs["size_budget_bytes"] = size_budget_bytes
    return buildfile, validate(buildfile, **kwargs)


def _print_diagnostics(diags):
    for diag in diags:
        where = "line %d" % diag["line"] if diag["line"] else "file"
        print("%s %s [%s]: %s" % (diag["severity"].upper(), where,
                                  diag["code"], diag["message"]))
        if diag.get("suggestion"):
            print("    suggestion: %s" % diag["suggestion"])


def cmd_check(args):
    buildfile, diags = _load(args.buildfile, host_root=args.host_root,
                             size_budget_bytes=args.budget)
    if buildfile is None:
        return 2
    _print_diagnostics(diags)
    counts = summarize(diags)
    print("%d error(s), %d warning(s), %d info"
          % (counts["error"], counts["warning"], counts["info"]))
    return 1 if counts["error"] else 0


def cmd_visualize(args):
    buildfile, diags = _load(args.buildfile, host_root=args.host_root)
    if buildfile is None:
        return 2
    analysis = analyze(buildfile, host_root=args.host_root)
    serve(buildfile, diags, analysis, source_name=args.buildfile,
          port=args.port)
    return 0


def cmd_fix(args):
    try:
        with open(args.buildfile, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    try:
        buildfile = parse_buildfile(text, source_name=args.buildfile)
    except ParseError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    diags = validate(buildfile)
    fixed, fixes = fix_text(text, diags)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(fixed)
        print("wrote %s" % args.output)
    else:
        sys.stdout.write(fixed)
        if not fixed.endswith("\n"):
            sys.stdout.write("\n")
    if fixes:
        for line_no, description in fixes:
            print("line %d: %s" % (line_no, description), file=sys.stderr)
        # Re-validate the fixed text and report what is left.
        remaining = validate(parse_buildfile(fixed))
        counts = summarize(remaining)
        print("after fix: %d error(s), %d warning(s), %d info"
              % (counts["error"], counts["warning"], counts["info"]),
              file=sys.stderr)
    else:
        print("no safe fixes apply", file=sys.stderr)
    return 0


def cmd_init(args):
    try:
        text = generate(args.target)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(text)
        print("wrote %s (%s starter buildfile)"
              % (args.output, args.target))
    else:
        sys.stdout.write(text)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="qnx-doctor",
        description="QNX mkifs buildfile doctor: validate, visualize, "
                    "fix, and generate starter buildfiles (QNX 8.0).")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="validate a buildfile")
    check.add_argument("buildfile")
    check.add_argument("--host-root", default=None)
    check.add_argument("--budget", type=int,
                       default=DEFAULT_SIZE_BUDGET_BYTES)
    check.set_defaults(func=cmd_check)

    vis = sub.add_parser("visualize", help="serve the local dashboard")
    vis.add_argument("buildfile")
    vis.add_argument("--host-root", default=None)
    vis.add_argument("--port", type=int, default=DEFAULT_PORT)
    vis.set_defaults(func=cmd_visualize)

    fix = sub.add_parser("fix", help="apply safe auto-fixes")
    fix.add_argument("buildfile")
    fix.add_argument("-o", "--output", default=None)
    fix.set_defaults(func=cmd_fix)

    init = sub.add_parser("init", help="write a starter buildfile")
    init.add_argument("--target", required=True, choices=list_targets())
    init.add_argument("-o", "--output", default=None)
    init.set_defaults(func=cmd_init)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

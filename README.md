# QNX Buildfile Doctor

A host tool that parses, validates, fixes, and visualizes **QNX 8.0 `mkifs`
buildfiles** — before a bad buildfile becomes an image that will not boot.
It runs on your Linux/macOS/Windows machine: no QNX target, no SDP, no
QEMU, no third-party packages. Pure Python 3 standard library.

Built for the **QNX Global Hackathon** (BlackBerry/Devpost), category
**Developer Tooling & Host Tools**.

## Why this exists

One typo in a buildfile can produce an OS image that never boots, or an
image that silently outgrows the board's flash. `mkifs` itself only fails
late — at image-build time, on the host, after you already wrote the file.
Buildfile Doctor catches the mistake at edit time, in the terminal, with a
line number and a fix suggestion:

```
$ ./qnx-doctor check examples/broken-demo.bld
ERROR line 8 [bootstrap-no-procnto]: .bootstrap has no procnto kernel.
    suggestion: Add procnto (e.g. procnto-smp-instr) to .bootstrap.
ERROR line 12 [unknown-attribute]: Unknown attribute 'frobnicate'.
    suggestion: Remove it, or check the QNX 8.0 mkifs reference for the correct spelling.
ERROR line 13 [world-writable]: File 'secret.txt' is world-writable in the image (perms=0777).
ERROR line 15 [duplicate-target]: Target 'libc.so' is listed twice (first at line 14).
WARNING line 11 [split-attributes]: Attributes split across 2 bracket groups; combine them in one pair of brackets.
5 error(s), 2 warning(s), 0 info
```

## What it does

| Feature | What you get |
|---|---|
| **Parser** (`src/parser.py`) | Full `mkifs` buildfile grammar: `[+attr]`/`[-attr]` and `[attr=value]` (combined in one bracket), `target=host` mappings, inline files `target={...}`, sticky attributes, comments, escapes, quoted filenames. |
| **Validator** (`src/validator.py`) | **30 static checks** in 4 groups — syntax, semantics, security, image size. Every diagnostic carries a code, a severity (error/warning/info), a line number, and a fix suggestion. |
| **Fixer** (`qnx-doctor fix`) | Applies only two safe, mechanical corrections the validator itself flags: merging split attribute brackets and adding a missing `[+script]` flag. Everything else is left byte-identical, and the result is re-validated. |
| **Visualizer** (`qnx-doctor visualize`) | Local dashboard (http://127.0.0.1:8765): validation report, SVG treemap of the image layout, per-directory and largest-file tables, and the boot sequence read from `.script`. Paste another buildfile into the form to analyze it without touching disk. |
| **Generator** (`qnx-doctor init`) | Minimal bootable starter buildfiles for `x86_64`, `aarch64le`, and `armv7` — each parses cleanly and validates with zero errors. |
| **Analyzer** (`src/analyzer.py`) | IFS model: per-file sizes (exact from host files or inline content, otherwise honestly marked unknown), per-directory totals, top-10 largest files, ordered boot steps from `.script`. |

## Quick start

```bash
git clone https://github.com/Herman-234/qnx-buildfile-doctor.git
cd qnx-buildfile-doctor
# No dependencies to install. Python 3.9+ (developed on 3.12.3).
./qnx-doctor check examples/minimal-x86_64.bld   # 0 error(s), 0 warning(s)
```

## Usage

```
qnx-doctor check FILE [--host-root DIR] [--budget BYTES]
qnx-doctor visualize FILE [--host-root DIR] [--port N]
qnx-doctor fix FILE [-o OUTPUT]
qnx-doctor init --target ARCH [-o OUTPUT]
```

- `check` — validate and print diagnostics. Exit code `0` = no errors,
  `1` = at least one error, `2` = cannot parse the file / bad arguments.
  `--host-root` resolves host files so the validator can check they exist
  and estimate the image size. `--budget` sets the image-size budget in
  bytes (default 16 MiB).
- `visualize` — serve the dashboard for one buildfile
  (default http://127.0.0.1:8765, `--port` to change it). `Ctrl-C` stops it.
- `fix` — write the corrected buildfile to stdout, or to `-o OUTPUT`.
  Only the two safe fixes are applied; the output is re-validated and the
  remaining diagnostics are reported on stderr.
- `init` — print (or `-o` write) a starter buildfile for
  `x86_64`, `aarch64le`, or `armv7`.

```bash
./qnx-doctor check myimage.bld --host-root ./rootfs --budget 8388608
./qnx-doctor fix myimage.bld -o myimage.fixed.bld
./qnx-doctor visualize myimage.bld --port 8765
./qnx-doctor init --target aarch64le -o aarch64.bld
```

## The 30 checks

### Syntax (9)

| Code | Severity | Meaning |
|---|---|---|
| `split-attributes` | warning | Attributes split across several bracket groups (`[uid=5] [gid=5]`) |
| `trailing-junk` | warning | Unexpected text after the host path |
| `duplicate-attribute` | warning | Same attribute named twice on one line |
| `sign-on-value-attr` | error | A `+`/`-` sign on a value or bare attribute |
| `bool-without-sign` | warning | Boolean attribute written without `+` or `-` |
| `unknown-attribute` | error | Attribute not in the QNX 8.0 `mkifs` reference |
| `deprecated-attribute` | warning | Attribute from an older QNX release (`code`) |
| `empty-inline` | error | Inline file with no content |
| `duplicate-section` | error | More than one `.bootstrap` or `.script` section |

### Semantics (15)

| Code | Severity | Meaning |
|---|---|---|
| `empty-image` | error | Buildfile lists no files at all |
| `missing-bootstrap` | error | No `.bootstrap` section |
| `bootstrap-no-startup` | error | `.bootstrap` has no `startup-*` program |
| `bootstrap-no-procnto` | error | `.bootstrap` has no `procnto` kernel |
| `bootstrap-no-path` | warning | `.bootstrap` sets no `PATH` |
| `bootstrap-no-virtual` | warning | `.bootstrap` has no `virtual=` boot spec |
| `missing-script` | warning | No `.script` section |
| `script-not-flagged` | error | `.script` entry without the `[+script]` attribute |
| `script-no-devc` | warning | `.script` starts no `devc-*` console driver |
| `script-no-reopen` | warning | `.script` never reopens a console |
| `duplicate-target` | error | Same target path listed twice (warning when `+dupignore` is set) |
| `no-files-after-bootstrap` | warning | Image has no files besides `.bootstrap`/`.script` |
| `missing-host-file` | error | Host file does not exist (needs `--host-root`; `[+optional]` files are exempt) |
| `search-path-missing` | warning | A `search=` path does not exist |
| `checksum-without-host` | warning | `sha256`/`sha512` given but there is no host file to check |

### Security (3)

| Code | Severity | Meaning |
|---|---|---|
| `world-writable` | error | File is world-writable in the image (`perms` has the `002` bit) |
| `world-writable-dir` | warning | Directories created by the entry are world-writable (`dperms`) |
| `setuid-setgid` | warning | File carries setuid or setgid bits in the image |

### Size (3)

| Code | Severity | Meaning |
|---|---|---|
| `image-size` | info | Estimated image size (from host file sizes) |
| `image-over-budget` | warning | Estimated image size exceeds `--budget` (default 16 MiB) |
| `large-file` | warning | A single file over 8 MiB in the image |

Size checks only run when `--host-root` is given, because without host
files there is nothing real to measure. See `METHOD.md` for exactly how
sizes are estimated — and what the tool honestly cannot know.

## Examples

`examples/` holds three buildfiles adapted from the `mkifs` examples in
the QNX 8.0 Neutrino Utilities Reference:

- `minimal-x86_64.bld` — minimal bootable x86_64 (BIOS) image; validates clean.
- `aarch64-network.bld` — aarch64 image with networking; shows sticky
  attributes, `[type=link]`, and `target=host` mappings.
- `broken-demo.bld` — intentionally broken (split brackets, missing
  startup/procnto, duplicate target, unknown attribute, world-writable
  file); use it to see the validator and the fixer work.

## Honest limits

- **Static only.** The tool parses and analyzes buildfiles; it does **not**
  run `mkifs`, does not build an image, and does not boot QNX. It cannot
  prove an image boots — it can only prove the buildfile has none of the
  30 problems above.
- **Sizes are estimates.** Image size is the sum of host file sizes plus
  inline content. It does not account for ELF stripping, compression, or
  `mkifs` packing overhead, so it is labeled an estimate everywhere it
  appears.
- **No SDP, no QEMU needed** — and none is used. The grammar and the
  attribute registry come from the public QNX 8.0 documentation
  (see `METHOD.md` for the exact sources).

## Project layout

```
qnx-doctor            CLI entry point (./qnx-doctor check|visualize|fix|init)
src/parser.py         mkifs buildfile grammar (544 lines)
src/attributes.py     41 known QNX 8.0 attributes, by kind
src/validator.py      30 checks + diagnostic format (609 lines)
src/analyzer.py       IFS model + boot sequence
src/generator.py      starter buildfiles (x86_64 / aarch64le / armv7)
src/server.py         local dashboard (stdlib http.server, SVG treemap)
src/cli.py            check / visualize / fix / init
tests/                96 tests, all passing (python3 -m unittest discover -s tests)
examples/             3 example buildfiles
docs/                 BUILD.md, METHOD.md, DEMO-VIDEO.md
```

## Hackathon

QNX Global Hackathon (BlackBerry QNX, via Devpost). Category:
**Developer Tooling & Host Tools**. Target: QNX 8.0. Submission:
public repo + demo video under 3 minutes.

## License

MIT — see `LICENSE`.

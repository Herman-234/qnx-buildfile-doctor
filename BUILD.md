# Build & Test — QNX Buildfile Doctor

## Requirements

- **Python 3.9+** (developed and tested on Python 3.12.3).
- **Zero third-party packages.** Only the Python standard library is used
  (`argparse`, `http.server`, `unittest`, `os`, `re`, `json`, `html`).
- No QNX target, no SDP download, no QEMU, no toolchain, no network.

## Run the tests

```bash
cd qnx-buildfile-doctor
python3 -m unittest discover -s tests
# Ran 96 tests in 0.05s — OK
```

There is no `pytest` dependency on purpose: the test suite must run on
any machine with a plain Python 3 install, including a judge's laptop.

Test files map 1:1 to source modules:

| Test file | Covers |
|---|---|
| `tests/test_parser.py` | Grammar: attributes, sticky attributes, inline files, escapes, comments, error lines |
| `tests/test_validator.py` | Each of the 30 checks: a passing case and a failing case |
| `tests/test_analyzer.py` | IFS model, sizes, directories, boot sequence |
| `tests/test_generator.py` | All three `init` targets validate clean |
| `tests/test_cli.py` | `check` / `fix` / `init` exit codes, `--budget` wiring, dashboard HTML (incl. escaping) |

## Run the tool

```bash
./qnx-doctor check examples/minimal-x86_64.bld
./qnx-doctor check examples/broken-demo.bld      # exit 1: 5 errors, 2 warnings
./qnx-doctor fix examples/broken-demo.bld -o /tmp/fixed.bld
./qnx-doctor init --target x86_64
./qnx-doctor visualize examples/aarch64-network.bld   # http://127.0.0.1:8765
```

The `qnx-doctor` launcher only adds `src/` to `sys.path` and calls
`src/cli.py:main()`. The modules also work as a package
(`from src.parser import parse_buildfile`) or as top-level modules
(`sys.path` including `src/`, `from parser import parse_buildfile`).

## Use it as a library

```python
from src.parser import parse_buildfile
from src.validator import validate, summarize
from src.analyzer import analyze

with open("myimage.bld") as f:
    bf = parse_buildfile(f.read())

diags = validate(bf, host_root="./rootfs", size_budget_bytes=8 * 1024 * 1024)
print(summarize(diags))   # {'error': 0, 'warning': 2, 'info': 1, 'total': 3}
info = analyze(bf, host_root="./rootfs")
print(info["total_size"], info["boot_sequence"])
```

## Extend it

**Add a validator check** (the most common extension):

1. Add one tuple to `CHECKS` in `src/validator.py`:
   `("my-check", "warning", "One-line title")`.
2. Add the detection in the matching `_check_*` method of `_Validator`
   (or a new one, called from `run()`), using `self._add(...)`.
3. Add a passing case and a failing case in `tests/test_validator.py`.
4. Add the row to the checks table in `README.md`.

**Add an attribute**: add the name to the right set in
`src/attributes.py` (`BOOLEAN_ATTRS`, `VALUE_ATTRS`, `BARE_ATTRS`, or
`BOOL_OR_BARE_ATTRS`) with a one-line description in `ATTRIBUTE_INFO`,
citing the QNX 8.0 `mkifs` reference. The validator picks it up
automatically — unknown attributes are an error, so a missing entry is
visible immediately.

**Add a starter target**: add one entry to `TARGETS` in
`src/generator.py` (`startup`, `virtual`, console driver, console
device). The template must validate with zero errors; the generator
tests assert that for every target.

## Release checklist (before a submission)

1. `python3 -m unittest discover -s tests` — all green.
2. `./qnx-doctor check examples/minimal-x86_64.bld` — 0 errors.
3. `./qnx-doctor check examples/broken-demo.bld` — 5 errors, 2 warnings
   (the documented demo input; do not "fix" the example itself).
4. `git status` clean; `LICENSE` present (MIT); `README.md`,
   `BUILD.md`, `METHOD.md` match the code at the tagged commit.
5. Demo video under 3 minutes, public on YouTube (see
   `docs/DEMO-VIDEO.md` for the script and scene plan).

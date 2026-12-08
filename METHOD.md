# Method — How QNX Buildfile Doctor Works (and What It Cannot Do)

## Sources

Everything in this tool is derived from public QNX documentation — no
SDP, no QEMU, no target hardware was used at any point.

| Source | What was taken from it |
|---|---|
| QNX 8.0 Neutrino Utilities Reference, `mkifs` — https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkifs.html (checked 8 Dec 2026) | The buildfile grammar and the attribute list: boolean/value/bare kinds, `+`/`-` signs, conditional `?`, sticky attributes, inline files, `target=host` mappings, `[type=link]`, `[data=copy]`. |
| QNX 8.0 documented buildfile examples (`shell.bld`, `.bootstrap` / `.script` samples) | Shape of a bootable image: `.bootstrap` needs a `startup-*` program, `PATH`, and `procnto`; `.script` needs `[+script]`, a `devc-*` console driver, and `reopen`. |
| QNX 6.3 `mkifs` reference (cross-check) | Which attributes are current vs. older releases (e.g. `code` is kept in the registry but flagged `deprecated-attribute`). |

The `examples/` buildfiles are adapted from the public `mkifs` examples
in the QNX 8.0 reference, with attribution in their header comments.

## Parser — grammar decisions

`src/parser.py` implements the `mkifs` grammar as documented:

- **Line shape:** `[attributes] file_specification`, both optional.
  Attributes on the same line as a filename modify only that file;
  attributes on a line by themselves are **sticky** and modify all
  subsequent files until replaced.
- **Attributes:** multiple attributes go in **one** pair of brackets
  (`[uid=5 gid=5]`). Split brackets (`[uid=5] [gid=5]`) still parse —
  the validator flags them, because `mkifs` treats them differently
  from what most authors intend.
- **Kinds:** boolean (`+name` / `-name`), value (`name=value`, no spaces
  around `=`), bare (no sign, no value, e.g. `ifs_csa`), and
  `bool_or_bare` (`compress`, which the 8.0 reference lists bare but
  older releases wrote `+|-compress`). A leading `?` makes any attribute
  conditional: it applies only if not already set.
- **File specs:** `path` (copied from host), `target=host` (fetched from
  host, placed at target), `target={...}` (inline file).
- **Inline files:** content cannot be on the same line as the opening or
  closing brace; `\\` escapes the next character (including `}` and
  newline); `#` inside an inline file is literal, not a comment.
- **Comments:** `#` starts a comment at line start or after whitespace.
  Outside inline files, `\\` escapes another backslash, a newline
  (line continuation), `$`, `"`, or `]` inside an attribute spec.
- **Filenames** may be double-quoted if they contain spaces.

Hard syntax errors (unbalanced brackets/braces, malformed lines) raise
`ParseError` with a line number; the CLI exits 2. Soft problems
(split brackets, trailing junk) are kept as diagnostics on the parsed
file so the validator can report them with a suggestion instead of
failing the whole parse.

## Attribute registry — 41 known attributes

`src/attributes.py` holds the registry: 11 boolean, 28 value, 1 bare
(`ifs_csa`), 1 bool-or-bare (`compress`). Every entry carries a
one-line description taken from the QNX 8.0 `mkifs` reference.
`code` is in the registry (value kind) but the validator flags it as
deprecated, because it belongs to older releases.

Any attribute **not** in the registry is an `unknown-attribute` error.
That is deliberate: a misspelled attribute is the most common silent
failure in a buildfile (`mkifs` ignores what it does not recognize),
so the tool fails loudly instead of guessing.

## Validator — 30 checks, 4 groups

`src/validator.py` runs 30 checks over the parsed AST:

- **Syntax (9):** bracket/attribute form problems that the parser
  tolerated but `mkifs` would misread.
- **Semantics (15):** the image must have files; exactly one
  `.bootstrap` with a `startup-*` program and `procnto`; `.script`
  must carry `[+script]` and start a console driver; no duplicate
  target paths (unless `+dupignore`); host files must exist when
  `--host-root` is given (`[+optional]` files are exempt).
- **Security (3):** world-writable files (`perms` with the `002` bit)
  are an error; world-writable directories (`dperms`) and
  setuid/setgid bits are warnings.
- **Size (3):** estimated total, over-budget, and single large file.

Every diagnostic is `{code, severity, message, line, suggestion}` and
is printed with its line number. Diagnostics are sorted by line, then
severity (error → warning → info), then code, so the most urgent
problem on the earliest line is reported first.

## Size estimation — exactly what is measured

Image size is estimated only when `--host-root` is given:

- A file's size is the **host file's byte size** (via `os.path.getsize`)
  or, for inline files, the **byte length of the inline text**.
- If neither exists, the size is `None` — reported as **unknown**, never
  guessed. The analyzer counts unknown files separately, and the
  dashboard shows them as such.
- The default budget is **16 MiB** (`--budget` overrides it); a single
  file over **8 MiB** triggers `large-file`.

What the estimate does **not** include: ELF stripping, `+compress`,
`mkifs` packing overhead, or alignment padding. Real images differ.
That is why every size in the tool is labeled an *estimate* — in the
diagnostic text, in the dashboard, and in this document.

## Fixer — what it will and will not change

`qnx-doctor fix` applies **exactly two** mechanical corrections, both
flagged by the validator itself:

1. Merge split attribute brackets (`[uid=5] [gid=5]` → `[uid=5 gid=5]`).
2. Add a missing `[+script]` flag to a `.script` line.

The fixer patches the original text lines and leaves **everything else
byte-identical**; it never invents content. After patching it
re-validates and reports what is left. Everything else — a missing
`startup`, an unknown attribute, a world-writable file, a duplicate
target — is reported, not silently "fixed", because each of those is a
decision only the buildfile author should make.

## Analyzer and dashboard

`src/analyzer.py` builds the IFS model from the AST: per-file target,
host, size + size source (`host` / `inline` / `unknown`), directory,
and flags (`is_link`, `is_bootstrap`, `is_script`); per-directory
totals; top-10 largest files; and the boot sequence parsed from
`.script` (comments stripped per the `mkifs` rule, leading `[+attr]`
markers skipped, trailing `&` recorded as background).

`src/server.py` serves one page over stdlib `http.server`
(http://127.0.0.1:8765 by default): validation report, an SVG treemap
computed server-side (directory → file, two levels, no JavaScript, no
external CSS), directory/largest/all-files tables, and the boot
timeline. `POST /analyze` re-analyzes pasted text in memory only;
nothing is written to disk. All rendered text is HTML-escaped
(tested: a `<script>` in a filename renders as `&lt;script&gt;`).

## Generator

`src/generator.py` holds three starter templates (`x86_64`,
`aarch64le`, `armv7`): kernel + console driver + shell, with
`.bootstrap` (startup program, `PATH`, `procnto-smp-instr`,
`virtual=`) and `[+script] .script` (console driver, `reopen`,
`[+session] esh`). The `armv7` template notes in a comment that the
startup program depends on the board/BSP (e.g. `startup-imx8`). Every
generated template parses cleanly and validates with zero errors —
asserted by the test suite for all three targets.

## Honest limits — read before trusting the tool

1. **It does not run `mkifs`.** It cannot build an image and cannot
   prove an image boots. It proves the buildfile has none of the 30
   problems above. A buildfile that passes all checks can still fail
   in `mkifs` for reasons this tool cannot see (e.g. a host file that
   is not a valid ELF for the target).
2. **Sizes are estimates** (see above). Do not size flash from them
   without margin.
3. **No ELF inspection.** The tool never opens a host binary, so it
   cannot tell you whether a file is the right architecture, whether
   it is stripped, or whether its shared libraries are present in the
   image. `missing-host-file` only checks existence.
4. **Grammar follows the public 8.0 reference.** Undocumented `mkifs`
   behavior, if any, is out of scope; the registry is the reference,
   not a dump of the `mkifs` binary.
5. **The dashboard binds localhost only** (`127.0.0.1`) and is meant
   for one developer at a time; it has no authentication and must not
   be exposed to a network.

## Tests

96 tests (`python3 -m unittest discover -s tests`), all passing at the
time of writing. Each validator check has a passing case and a failing
case; the parser is tested against documented examples plus edge cases
(sticky attributes, escapes, quoted names, empty inline files); the
generator is tested for all three targets; the dashboard is tested for
all sections and for HTML escaping.

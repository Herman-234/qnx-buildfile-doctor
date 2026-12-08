"""Registry of known mkifs (QNX 8.0) buildfile attributes.

Source: QNX 8.0 Neutrino Utilities Reference, mkifs
https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkifs.html
(checked 8 Dec 2026). Also cross-checked against the QNX 6.3 mkifs page
and the documented buildfile examples (shell.bld, .bootstrap/.script).

Attribute kinds:
  - "bool":  boolean, written +name or -name (e.g. [+script], [-raw]).
  - "value": value attribute, written name=value, no spaces around '='.
  - "bare":  bare attribute, written with no sign and no value
             (e.g. ifs_csa, compress).
  - "bool_or_bare": accepts +name / -name and also the bare name
             (compress is listed bare in the 8.0 reference but was
             +|-compress in older releases).
A leading '?' makes any attribute conditional: it is set only if it
has not already been set (e.g. ?+bigendian).
"""

# Boolean attributes: +name / -name
BOOLEAN_ATTRS = frozenset({
    "autolink",
    "big_pages",
    "bigendian",
    "dupignore",
    "followlink",
    "include",
    "keeplinked",
    "optional",
    "page_align",
    "raw",
    "script",
})

# Value attributes: name=value
VALUE_ATTRS = frozenset({
    "autoso",       # autoso=action
    "cd",           # cd=pathname
    "chain",        # chain=addr
    "cksum",        # cksum=number
    "code",         # code=uip_spec (older releases; kept for compat)
    "data",         # data=uip_spec, e.g. data=copy
    "dperms",       # dperms=perms_spec
    "drop",         # drop=[pattern]
    "filter",       # filter=filter_spec
    "gid",          # gid=id_spec
    "image",        # image=addr_space_spec
    "keepsection",  # keepsection=section_list
    "linker",       # linker= [linker_id_spec] linker_spec
    "module",       # module=name
    "mount",        # mount=mountpoint
    "mtime",        # mtime=time_spec
    "pagesizes",    # pagesizes=size[,size]...
    "perms",        # perms=perms_spec
    "phys_align",   # phys_align=size
    "physical",     # physical=boot_spec
    "prefix",       # prefix=prefix_spec
    "ram",          # ram=addr_space_spec
    "search",       # search=path:path:...
    "sha256",       # sha256=hex_string
    "sha512",       # sha512=hex_string
    "type",         # type=file_type (link, dir, ...)
    "uid",          # uid=id_spec
    "virtual",      # virtual=boot_spec, e.g. virtual=x86_64,bios
})

# Bare attributes: written with no sign and no value.
BARE_ATTRS = frozenset({
    "ifs_csa",
})

# Attributes that accept both bare and +/-- forms.
BOOL_OR_BARE_ATTRS = frozenset({
    "compress",
})

#: All known attribute names (any kind).
KNOWN_ATTRS = BOOLEAN_ATTRS | VALUE_ATTRS | BARE_ATTRS | BOOL_OR_BARE_ATTRS

#: One-line descriptions (from the QNX 8.0 mkifs reference).
ATTRIBUTE_INFO = {
    "autolink": "Link the file into the image automatically (bool).",
    "autoso": "Action to take for shared objects (value).",
    "big_pages": "Use large pages for the file (bool).",
    "bigendian": "File is big-endian (bool).",
    "cd": "Change directory before including the file (value).",
    "chain": "Chain-load address for the boot image (value).",
    "cksum": "Checksum value for the file (value).",
    "code": "Code segment spec (value, older releases).",
    "compress": "Compress the file in the image (bool/bare).",
    "data": "Data segment spec, e.g. data=copy (value).",
    "dperms": "Default permissions for directories created by the entry (value).",
    "drop": "Drop files matching the pattern (value).",
    "dupignore": "Ignore duplicate target paths instead of erroring (bool).",
    "filter": "Filter spec applied to the file (value).",
    "followlink": "Follow symlinks when copying the host file (bool).",
    "gid": "Group id owning the file in the image (value).",
    "ifs_csa": "Mark the image with a CSA signature (bare).",
    "image": "Address space spec for the image (value).",
    "include": "Include the file even if normally skipped (bool).",
    "keeplinked": "Keep the linked output (.sym) on the host (bool).",
    "keepsection": "ELF sections not to strip from this file (value).",
    "linker": "Linker to run for bootstrap executables (value).",
    "module": "Module name for the file (value).",
    "mount": "Mountpoint for the file (value).",
    "mtime": "Modification time override for the file (value).",
    "optional": "File is optional; missing host file is not an error (bool).",
    "page_align": "Page-align the file in the image (bool).",
    "pagesizes": "Page sizes for the file (value).",
    "perms": "Permissions for the file in the image (value).",
    "phys_align": "Physical alignment for the file (value).",
    "physical": "Physical boot spec, e.g. physical=x86,srec (value).",
    "prefix": "Prefix prepended to target paths (value).",
    "ram": "RAM address space spec (value).",
    "raw": "Keep debugging/source info; do not strip (bool).",
    "script": "File is a startup script (bool).",
    "search": "Colon-separated host search paths (value).",
    "sha256": "Expected SHA-256 of the host file (value).",
    "sha512": "Expected SHA-512 of the host file (value).",
    "type": "File type, e.g. type=link (value).",
    "uid": "User id owning the file in the image (value).",
    "virtual": "Virtual boot spec, e.g. virtual=x86_64,bios (value).",
}


def attribute_kind(name):
    """Return 'bool', 'value', 'bare', 'bool_or_bare', or None if unknown."""
    if name in BOOLEAN_ATTRS:
        return "bool"
    if name in VALUE_ATTRS:
        return "value"
    if name in BARE_ATTRS:
        return "bare"
    if name in BOOL_OR_BARE_ATTRS:
        return "bool_or_bare"
    return None


def is_known_attribute(name):
    """True if the attribute name is in the QNX 8.0 mkifs reference."""
    return name in KNOWN_ATTRS

"""Local dashboard for QNX Buildfile Doctor (stdlib http.server only).

Serves one HTML page: validation report + IFS layout (tables and an
SVG treemap) + boot timeline for a parsed buildfile. No external
JavaScript or CSS; the treemap is computed server-side as SVG.

Endpoints:
    GET  /          dashboard for the buildfile given at startup
    POST /analyze   re-analyze buildfile text pasted into the form
                    (in memory only; nothing is written to disk)

Run it from the CLI (`qnx-doctor visualize file.bld`) or:
    from server import serve
    serve(buildfile, diagnostics, analysis, source_name="file.bld")
"""

import html
import json
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:  # package import (src.server)
    from .analyzer import analyze
    from .parser import parse_buildfile
    from .validator import validate
except ImportError:  # top-level import (src/ on sys.path)
    from analyzer import analyze
    from parser import parse_buildfile
    from validator import validate

DEFAULT_PORT = 8765

_PALETTE = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f",
            "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac"]

_CSS = """
body{font-family:system-ui,sans-serif;margin:0 auto;max-width:1000px;
padding:16px;color:#222}
h1{font-size:22px}h2{font-size:18px;border-bottom:1px solid #ccc;
padding-bottom:4px}
table{border-collapse:collapse;width:100%;margin:8px 0}
th,td{border:1px solid #ccc;padding:4px 8px;text-align:left;
font-size:14px}
th{background:#eee}
.badge{display:inline-block;padding:1px 8px;border-radius:10px;
color:#fff;font-size:12px}
.error{background:#c0392b}.warning{background:#e67e22}.info{background:#2980b9}
.ok{background:#27ae60}
.mono{font-family:monospace}
.muted{color:#666;font-size:13px}
textarea{width:100%;height:180px;font-family:monospace}
button{padding:6px 14px;font-size:14px}
svg text{font-family:monospace}
"""

# ---------------------------------------------------------------------------
# Treemap (server-side SVG, two levels: directory -> file)
# ---------------------------------------------------------------------------


def _strip_rects(items, x, y, w, h, horizontal):
    """Slice `items` [(label, size)] across one strip; return rects."""
    total = sum(size for _, size in items)
    if total <= 0 or not items:
        return []
    rects = []
    offset = 0.0
    for label, size in items:
        frac = size / total
        if horizontal:
            rw = w * frac
            rects.append((label, size, x + offset, y, rw, h))
            offset += rw
        else:
            rh = h * frac
            rects.append((label, size, x, y + offset, w, rh))
            offset += rh
    return rects


def treemap_svg(analysis, width=960, height=360):
    """SVG treemap of known-size files, grouped by directory."""
    sized = [f for f in analysis["files"]
             if f["size"] is not None and f["size"] > 0]
    if not sized:
        return "<p class=muted>No files with a known size to draw.</p>"
    by_dir = {}
    for f in sized:
        by_dir.setdefault(f["directory"], []).append(f)
    dir_items = sorted(
        ((d, sum(f["size"] for f in fs)) for d, fs in by_dir.items()),
        key=lambda pair: pair[1], reverse=True)
    outer = _strip_rects(dir_items, 0, 0, width, height, horizontal=True)
    parts = ['<svg width="%d" height="%d" viewBox="0 0 %d %d">'
             % (width, height, width, height)]
    color = 0
    for (dirname, _, dx, dy, dw, dh) in outer:
        files = sorted(by_dir[dirname], key=lambda f: f["size"],
                       reverse=True)
        inner = _strip_rects(
            [(f["target"], f["size"]) for f in files],
            dx, dy, dw, dh, horizontal=False)
        for (label, size, fx, fy, fw, fh) in inner:
            fill = _PALETTE[color % len(_PALETTE)]
            color += 1
            parts.append(
                '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" '
                'fill="%s" stroke="#fff" stroke-width="1">'
                '<title>%s — %s</title></rect>'
                % (fx, fy, max(fw - 1, 0), max(fh - 1, 0), fill,
                   html.escape(label), _fmt_size(size)))
            if fw > 70 and fh > 20:
                short = label.rsplit("/", 1)[-1]
                parts.append(
                    '<text x="%.1f" y="%.1f" font-size="11" fill="#fff">'
                    '%s</text>' % (fx + 4, fy + 15, html.escape(short)))
        if dw > 90 and dh > 22:
            parts.append(
                '<text x="%.1f" y="%.1f" font-size="12" font-weight="bold" '
                'fill="#222">%s</text>' % (dx + 4, dy + 15,
                                           html.escape(dirname)))
    parts.append("</svg>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# HTML rendering
# ---------------------------------------------------------------------------


def _fmt_size(size):
    if size is None:
        return "unknown"
    if size < 1024:
        return "%d B" % size
    if size < 1024 * 1024:
        return "%.1f KB" % (size / 1024.0)
    return "%.2f MB" % (size / (1024.0 * 1024.0))


def _severity_counts(diagnostics):
    counts = {"error": 0, "warning": 0, "info": 0}
    for diag in diagnostics:
        counts[diag["severity"]] = counts.get(diag["severity"], 0) + 1
    return counts


def _diag_rows(diagnostics):
    rows = []
    order = {"error": 0, "warning": 1, "info": 2}
    for diag in sorted(diagnostics,
                       key=lambda d: (order[d["severity"]],
                                      d["line"] or 0, d["code"])):
        line = ("line %d" % diag["line"]) if diag["line"] else "file"
        rows.append(
            "<tr><td><span class='badge %s'>%s</span></td>"
            "<td>%s</td><td class=mono>%s</td><td>%s</td><td>%s</td></tr>"
            % (diag["severity"], diag["severity"], line,
               html.escape(diag["code"]),
               html.escape(diag["message"]),
               html.escape(diag.get("suggestion") or "")))
    return "".join(rows)


def render_dashboard(analysis, diagnostics, source_name="buildfile"):
    """Render the full dashboard HTML for one analysis."""
    counts = _severity_counts(diagnostics)
    status = ("<span class='badge ok'>OK — no errors</span>"
              if counts["error"] == 0
              else "<span class='badge error'>%d error(s)</span>"
              % counts["error"])
    dir_rows = "".join(
        "<tr><td class=mono>%s</td><td>%d</td><td>%s</td><td>%d</td></tr>"
        % (html.escape(d), info["file_count"],
           _fmt_size(info["known_size"]), info["unknown_count"])
        for d, info in sorted(
            analysis["directories"].items(),
            key=lambda kv: kv[1]["known_size"], reverse=True))
    file_rows = "".join(
        "<tr><td class=mono>%s</td><td>%s</td><td>%s</td><td>%d</td></tr>"
        % (html.escape(f["target"]), _fmt_size(f["size"]),
           f["size_source"], f["line"] or 0)
        for f in analysis["files"])
    largest_rows = "".join(
        "<tr><td class=mono>%s</td><td>%s</td></tr>"
        % (html.escape(f["target"]), _fmt_size(f["size"]))
        for f in analysis["largest"])
    boot_items = "".join(
        "<li><b>%d.</b> <span class=mono>%s</span> %s%s</li>"
        % (step["index"], html.escape(step["command"]),
           html.escape(step["args"]),
           " <span class='badge info'>&amp;</span>"
           if step["background"] else "")
        for step in analysis["boot_sequence"])
    boot_html = ("<ol>%s</ol>" % boot_items) if boot_items else \
        "<p class=muted>No .script section, so no boot sequence.</p>"
    return """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>QNX Buildfile Doctor — %s</title>
<style>%s</style></head><body>
<h1>QNX Buildfile Doctor</h1>
<p class=muted>Source: <span class=mono>%s</span> &middot;
%d file(s), %d with unknown size &middot;
estimated total %s &middot; %s</p>
<p>%s &middot; %d error(s), %d warning(s), %d info</p>

<h2>Validation report</h2>
<table><tr><th>Severity</th><th>Where</th><th>Code</th>
<th>Message</th><th>Suggestion</th></tr>%s</table>

<h2>Image layout (treemap)</h2>
<p class=muted>Rectangles are files with a known size, grouped by
directory. Sizes are exact for host files and inline content;
files without a host file are listed below as unknown.</p>
%s

<h2>Directories</h2>
<table><tr><th>Directory</th><th>Files</th><th>Known size</th>
<th>Unknown</th></tr>%s</table>

<h2>Largest files</h2>
<table><tr><th>Target</th><th>Size</th></tr>%s</table>

<h2>All files</h2>
<table><tr><th>Target</th><th>Size</th><th>Source</th>
<th>Line</th></tr>%s</table>

<h2>Boot sequence (.script)</h2>
%s

<h2>Analyze another buildfile</h2>
<form method="POST" action="/analyze">
<textarea name="buildfile" placeholder="Paste a buildfile here...">
</textarea><br>
<button type="submit">Analyze</button>
</form>
<p class=muted>QNX Buildfile Doctor — host tool for QNX 8.0 mkifs
buildfiles. Sizes are estimates from host files and inline content;
this tool does not run mkifs.</p>
</body></html>""" % (
        html.escape(source_name), _CSS, html.escape(source_name),
        analysis["total_files"], analysis["unknown_count"],
        _fmt_size(analysis["total_size"]), status,
        status, counts["error"], counts["warning"], counts["info"],
        _diag_rows(diagnostics), treemap_svg(analysis),
        dir_rows, largest_rows, file_rows, boot_html)


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------


def make_handler(state):
    """Build a request handler bound to mutable `state` dict.

    state keys: buildfile, diagnostics, analysis, source_name.
    """

    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep stdout quiet
            pass

        def _send_html(self, body, status=200):
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send_html(render_dashboard(
                    state["analysis"], state["diagnostics"],
                    state["source_name"]))
            else:
                self._send_html("<h1>404</h1><p>Only / exists.</p>",
                                status=404)

        def do_POST(self):
            if self.path != "/analyze":
                self._send_html("<h1>404</h1><p>Only /analyze exists.</p>",
                                status=404)
                return
            length = int(self.headers.get("Content-Length") or 0)
            fields = urllib.parse.parse_qs(
                self.rfile.read(length).decode("utf-8", "replace"))
            text = fields.get("buildfile", [""])[0]
            try:
                buildfile = parse_buildfile(text, source_name="pasted")
            except Exception as exc:  # ParseError
                self._send_html(
                    "<h1>Parse error</h1><p>%s</p>"
                    "<p><a href='/'>Back</a></p>" % html.escape(str(exc)),
                    status=400)
                return
            state["buildfile"] = buildfile
            state["diagnostics"] = validate(buildfile)
            state["analysis"] = analyze(buildfile)
            state["source_name"] = "pasted buildfile"
            self._send_html(render_dashboard(
                state["analysis"], state["diagnostics"],
                state["source_name"]))

    return DashboardHandler


def create_server(buildfile, diagnostics=None, analysis=None,
                  source_name="buildfile", host="127.0.0.1", port=0):
    """Create (but do not start) the dashboard HTTP server."""
    if diagnostics is None:
        diagnostics = validate(buildfile)
    if analysis is None:
        analysis = analyze(buildfile)
    state = {"buildfile": buildfile, "diagnostics": diagnostics,
             "analysis": analysis, "source_name": source_name}
    return ThreadingHTTPServer((host, port), make_handler(state))


def serve(buildfile, diagnostics=None, analysis=None,
          source_name="buildfile", host="127.0.0.1", port=DEFAULT_PORT):
    """Start the dashboard server (blocking) and print its URL."""
    server = create_server(buildfile, diagnostics, analysis,
                           source_name, host, port)
    print("QNX Buildfile Doctor dashboard at http://%s:%d/"
          % server.server_address[:2])
    print("Press Ctrl-C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return server

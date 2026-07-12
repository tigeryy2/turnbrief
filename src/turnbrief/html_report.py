from __future__ import annotations

import html
import os
import re
import uuid
from pathlib import Path

import nh3

CSP = (
    "default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src 'none'; "
    "connect-src 'none'; media-src 'none'; object-src 'none'; frame-src 'none'; "
    "base-uri 'none'; form-action 'none'"
)

REPORT_BASE_CSS = """:root {
  color-scheme: light;
  --tb-bg: #fbfbfc;
  --tb-surface: #ffffff;
  --tb-ink: #17202e;
  --tb-muted: #667085;
  --tb-line: rgba(23, 32, 46, 0.10);
  --tb-accent: #3157d5;
  --tb-accent-soft: #edf1ff;
  --tb-good: #08785a;
  --tb-good-soft: #e4f6ef;
  --tb-warn: #9a5b13;
  --tb-warn-soft: #fff2d8;
  --tb-bad: #b42318;
  --tb-bad-soft: #fee9e7;
  --tb-shadow: 0 0 0 1px rgba(0, 0, 0, 0.06), 0 1px 2px rgba(23, 32, 46, 0.05);
}
* { box-sizing: border-box; }
html { -webkit-font-smoothing: antialiased; -moz-osx-font-smoothing: grayscale; }
body { margin: 0; background: var(--tb-bg); color: var(--tb-ink); font: 15.5px/1.62 ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
.tb-page { display: grid; grid-template-columns: 230px minmax(0, 1fr); width: min(1480px, 100%); min-height: 100vh; margin: 0 auto; background: var(--tb-surface); }
.tb-page--plain { display: block; max-width: 980px; }
.tb-sidebar { position: sticky; top: 0; align-self: start; height: 100vh; overflow-y: auto; padding: 44px 24px; border-right: 1px solid var(--tb-line); background: var(--tb-surface); }
.tb-brand { margin-bottom: 52px; font-size: 1.35rem; font-weight: 800; letter-spacing: -0.03em; }
.tb-toc { display: flex; flex-direction: column; gap: 3px; }
.tb-toc a { display: flex; align-items: center; min-height: 40px; padding: 8px 10px; border-radius: 8px; color: #344054; font-size: 0.9rem; font-weight: 620; text-decoration: none; }
.tb-toc a:hover, .tb-toc a:focus-visible { background: var(--tb-accent-soft); color: var(--tb-accent); }
.tb-content { min-width: 0; padding: 0 clamp(28px, 5vw, 72px); }
main { width: min(1000px, 100%); margin: 0; padding: 52px 0 80px; }
header, .tb-header { margin-bottom: 32px; }
h1, h2, h3, h4 { color: var(--tb-ink); line-height: 1.18; letter-spacing: -0.02em; text-wrap: balance; }
h1 { max-width: 1000px; margin: 0 0 12px; font-size: clamp(2rem, 4vw, 2.85rem); }
h2 { margin: 44px 0 14px; font-size: clamp(1.35rem, 2vw, 1.65rem); scroll-margin-top: 24px; }
h3 { margin: 0 0 8px; font-size: 1rem; }
p, li, dd, figcaption, blockquote { text-wrap: pretty; }
p { margin: 0 0 12px; }
a { color: var(--tb-accent); }
a:focus-visible, summary:focus-visible { border-radius: 4px; outline: 3px solid rgba(49, 87, 213, 0.28); outline-offset: 3px; }
.tb-lede { max-width: 760px; color: var(--tb-ink); font-size: 1.04rem; }
.muted, .note { color: inherit; }
code { padding: 0.12em 0.35em; border-radius: 5px; background: #eef0f3; font: 0.9em/1.45 ui-monospace, SFMono-Regular, Menlo, monospace; }
pre { overflow-x: auto; padding: 16px; border-radius: 12px; background: #151b26; color: #f6f7f9; }
pre code { padding: 0; background: transparent; color: inherit; }
section { margin-top: 44px; }
article { margin-top: 24px; }
hr { margin: 36px 0; border: 0; border-top: 1px solid var(--tb-line); }
.tb-kicker { margin: 0 0 8px; color: var(--tb-accent); font-size: 0.76rem; font-weight: 750; letter-spacing: 0.09em; text-transform: uppercase; }
.tb-repo { margin: 0 0 8px; color: var(--tb-muted); font-size: 0.74rem; font-weight: 700; letter-spacing: 0.04em; line-height: 1.4; }
.tb-meta { display: flex; flex-wrap: wrap; gap: 8px 18px; color: var(--tb-ink); font-size: 0.86rem; font-variant-numeric: tabular-nums; }
.tb-summary { margin: 28px 0 40px; padding: 20px 22px; border-left: 3px solid var(--tb-accent); border-radius: 3px 10px 10px 3px; background: #f7f9ff; box-shadow: 0 0 0 1px rgba(49, 87, 213, 0.12); }
.tb-summary h2 { margin-top: 0; }
.tb-summary-label { margin-bottom: 7px; color: var(--tb-accent); font-size: 0.75rem; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase; }
.tb-status { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 14px; margin-top: 18px; padding-top: 16px; border-top: 1px solid var(--tb-line); }
.tb-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.tb-panel { padding: 0; border: 0; border-radius: 0; background: transparent; box-shadow: none; }
.tb-panel > :last-child, .tb-summary > :last-child, .tb-callout > :last-child { margin-bottom: 0; }
.tb-timeline { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 0; margin: 24px 0; border-block: 1px solid var(--tb-line); counter-reset: turnbrief-step; }
.tb-timeline::before { content: none; }
.tb-step { position: static; min-height: 0; margin: 0; padding: 16px 18px 18px 0; border: 0; border-right: 1px solid var(--tb-line); border-radius: 0; background: transparent; box-shadow: none; }
.tb-step:last-child { border-right: 0; }
.tb-step::before { position: static; display: block; width: auto; height: auto; margin: 0 0 8px; border: 0; border-radius: 0; counter-increment: turnbrief-step; content: "Step " counter(turnbrief-step); background: transparent; color: var(--tb-accent); font-size: 0.7rem; font-weight: 800; letter-spacing: 0.07em; text-transform: uppercase; }
.tb-plan { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); margin: 28px 0 12px; border-block: 1px solid var(--tb-line); }
.tb-plan-stage { min-width: 0; padding: 20px 24px 22px; border-right: 1px solid var(--tb-line); line-height: 1.5; }
.tb-plan-stage:first-child { padding-left: 0; }
.tb-plan-stage:last-child { padding-right: 0; border-right: 0; }
.tb-plan-stage strong { display: block; margin: 9px 0 7px; font-size: 1.02rem; }
.tb-plan-state { display: block; color: var(--tb-muted); font-size: 0.72rem; font-weight: 800; letter-spacing: 0.07em; text-transform: uppercase; }
.tb-plan-stage.done .tb-plan-state { color: var(--tb-good); }
.tb-plan-stage.current .tb-plan-state { color: var(--tb-accent); }
.tb-flow { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 8px; margin: 24px 0; }
.tb-flow-node { position: relative; padding: 14px; border-radius: 10px; background: var(--tb-surface); box-shadow: var(--tb-shadow); text-align: center; }
.tb-flow-node:not(:last-child)::after { position: absolute; z-index: 2; top: 50%; right: -11px; content: "→"; color: var(--tb-muted); font-weight: 800; transform: translateY(-50%); }
.tb-flow-node strong { display: block; margin-bottom: 3px; }
.tb-flow-node small { color: var(--tb-muted); }
.tb-compare { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 20px 0; }
.tb-compare-unit { padding: 18px; border-radius: 12px; background: var(--tb-surface); box-shadow: var(--tb-shadow); }
.tb-compare-unit h3 { margin-bottom: 10px; }
.tb-compare-unit.before h3 { color: var(--tb-warn); }
.tb-compare-unit.after h3 { color: var(--tb-good); }
.tb-bars { margin: 22px 0; }
.tb-bar-row { display: grid; grid-template-columns: 150px minmax(0, 1fr) 56px; gap: 12px; align-items: center; padding: 8px 0; }
.tb-bar-track { height: 10px; overflow: hidden; border-radius: 999px; background: #e9edf3; }
.tb-bar-fill { height: 100%; border-radius: inherit; background: var(--tb-accent); }
.tb-bar-fill.good { background: var(--tb-good); }
.tb-bar-100 { width: 100%; }
.tb-bar-75 { width: 75%; }
.tb-bar-50 { width: 50%; }
.tb-bar-25 { width: 25%; }
.tb-bar-row > span:last-child { color: var(--tb-muted); font-size: 0.84rem; font-variant-numeric: tabular-nums; text-align: right; }
.tb-checklist { margin: 0; padding: 0; list-style: none; }
.tb-checklist li { position: relative; margin: 9px 0; padding-left: 26px; }
.tb-checklist li::before { position: absolute; left: 0; content: "○"; color: var(--tb-muted); font-weight: 800; }
.tb-checklist .done::before { content: "✓"; color: var(--tb-good); }
.tb-badge { display: inline-flex; align-items: center; min-height: 25px; padding: 3px 9px; border-radius: 999px; background: #eceff3; color: #475467; font-size: 0.75rem; font-weight: 750; line-height: 1; }
.tb-badge.tb-good { background: var(--tb-good-soft); color: var(--tb-good); }
.tb-badge.tb-warn { background: var(--tb-warn-soft); color: var(--tb-warn); }
.tb-badge.tb-bad { background: var(--tb-bad-soft); color: var(--tb-bad); }
.tb-callout { padding: 0 0 0 16px; border-left: 2px solid #b9c7ee; border-radius: 0; background: transparent; }
.tb-evidence { color: var(--tb-ink); font-size: 1rem; }
.tb-next { margin-top: 48px; padding-top: 2px; border-top: 2px solid var(--tb-ink); }
.tb-next h2, .tb-next h3 { color: var(--tb-ink); }
.tb-table-scroll { width: 100%; overflow-x: auto; border-radius: 12px; box-shadow: 0 0 0 1px var(--tb-line); }
table { width: 100%; border-collapse: collapse; background: var(--tb-surface); }
th, td { min-width: 130px; padding: 11px 13px; border-bottom: 1px solid var(--tb-line); text-align: left; vertical-align: top; }
th { color: #475467; background: #f0f2f5; font-size: 0.72rem; letter-spacing: 0.05em; text-transform: uppercase; }
tr:last-child td { border-bottom: 0; }
details { margin: 20px 0; padding: 14px 0; border-block: 1px solid var(--tb-line); border-radius: 0; background: transparent; box-shadow: none; }
summary { cursor: pointer; font-weight: 700; }
img, svg { max-width: 100%; height: auto; }
footer { margin-top: 48px; padding-top: 18px; border-top: 1px solid var(--tb-line); color: var(--tb-muted); font-size: 0.78rem; }
@media (max-width: 900px) {
  .tb-page { display: block; }
  .tb-sidebar { position: sticky; z-index: 10; top: 0; width: 100%; height: auto; padding: 10px 16px; border-right: 0; border-bottom: 1px solid var(--tb-line); }
  .tb-brand { display: none; }
  .tb-toc { flex-direction: row; gap: 4px; overflow-x: auto; }
  .tb-toc a { flex: 0 0 auto; white-space: nowrap; }
  .tb-content { padding: 0 24px; }
  main { width: 100%; padding: 36px 0 56px; }
  h2 { scroll-margin-top: 72px; }
  .tb-grid { grid-template-columns: 1fr; }
  .tb-summary { padding: 18px; border-radius: 3px 10px 10px 3px; }
  h2 { margin-top: 32px; }
}
@media (max-width: 560px) {
  .tb-content { padding: 0 16px; }
  h1 { font-size: 2rem; }
  .tb-timeline { grid-template-columns: 1fr; gap: 10px; }
  .tb-step { padding: 14px 0; border-right: 0; border-bottom: 1px solid var(--tb-line); }
  .tb-step:last-child { border-bottom: 0; }
  .tb-plan, .tb-flow, .tb-compare { grid-template-columns: 1fr; }
  .tb-plan-stage, .tb-plan-stage:first-child, .tb-plan-stage:last-child { padding: 18px 0; border-right: 0; border-bottom: 1px solid var(--tb-line); }
  .tb-plan-stage:last-child { border-bottom: 0; }
  .tb-flow-node:not(:last-child)::after { display: none; }
  .tb-bar-row { grid-template-columns: 110px minmax(0, 1fr) 48px; }
}
@media print {
  body { background: #fff; }
  .tb-page { display: block; }
  .tb-sidebar { display: none; }
  .tb-content { padding: 0; }
  main { width: 100%; padding: 0; }
  .tb-summary, .tb-panel, .tb-step, .tb-next, .tb-table-scroll { box-shadow: 0 0 0 1px #ddd; }
  details { break-inside: avoid; }
}"""

ALLOWED_TAGS = {
    "html",
    "head",
    "title",
    "style",
    "body",
    "main",
    "header",
    "footer",
    "section",
    "article",
    "nav",
    "aside",
    "div",
    "span",
    "h1",
    "h2",
    "h3",
    "h4",
    "p",
    "br",
    "hr",
    "ul",
    "ol",
    "li",
    "dl",
    "dt",
    "dd",
    "strong",
    "em",
    "small",
    "mark",
    "code",
    "pre",
    "blockquote",
    "table",
    "thead",
    "tbody",
    "tfoot",
    "tr",
    "th",
    "td",
    "caption",
    "a",
    "img",
    "figure",
    "figcaption",
    "details",
    "summary",
    "svg",
    "g",
    "path",
    "circle",
    "rect",
    "line",
    "polyline",
    "polygon",
    "text",
}

GLOBAL_ATTRIBUTES = {"class", "id", "role", "aria-label", "title"}
ALLOWED_ATTRIBUTES = {
    "*": GLOBAL_ATTRIBUTES,
    "a": {"href"},
    "img": {"src", "alt", "width", "height"},
    "th": {"colspan", "rowspan", "scope"},
    "td": {"colspan", "rowspan"},
    "svg": {"viewBox", "width", "height", "xmlns", "aria-label", "role"},
    "g": {"fill", "stroke", "transform"},
    "path": {"d", "fill", "stroke", "stroke-width"},
    "circle": {"cx", "cy", "r", "fill", "stroke"},
    "rect": {"x", "y", "width", "height", "rx", "fill", "stroke"},
    "line": {"x1", "y1", "x2", "y2", "stroke", "stroke-width"},
    "polyline": {"points", "fill", "stroke"},
    "polygon": {"points", "fill", "stroke"},
    "text": {"x", "y", "fill", "text-anchor", "font-size"},
}


def _extract_document(value: str) -> str:
    value = re.sub(r"^\s*```(?:html)?\s*", "", value, flags=re.I)
    value = re.sub(r"\s*```\s*$", "", value)
    start = value.lower().find("<html")
    if start >= 0:
        value = value[start:]
    return value


def _safe_css(css: str) -> str | None:
    # CSP is the final boundary against escaped or obfuscated external fetches.
    if "<" in css or re.search(
        r"@import|url\s*\(|expression\s*\(|javascript:|-moz-binding", css, re.I
    ):
        return None
    return css


def _document_parts(document: str) -> tuple[str, list[str], str]:
    titles = re.findall(r"<title[^>]*>([\s\S]*?)</title\s*>", document, flags=re.I)
    title = "Turnbrief"
    if titles:
        title = html.unescape(re.sub(r"<[^>]+>", "", titles[-1])).strip()[:160] or title
    document = re.sub(r"<title[^>]*>[\s\S]*?</title\s*>", "", document, flags=re.I)

    styles: list[str] = []

    def capture_style(match: re.Match[str]) -> str:
        css = _safe_css(match.group(1))
        if css:
            styles.append(css)
        return ""

    document = re.sub(
        r"<style[^>]*>([\s\S]*?)</style(?:\s[^>]*)?/?>",
        capture_style,
        document,
        flags=re.I,
    )
    document = re.sub(r"<!doctype[^>]*>", "", document, flags=re.I)
    document = re.sub(r"<head(?:\s[^>]*)?>[\s\S]*?</head\s*>", "", document, flags=re.I)
    document = re.sub(r"</?(?:html|body)(?:\s[^>]*)?>", "", document, flags=re.I)
    return title, styles, document


def _add_table_of_contents(document: str) -> str:
    document = re.sub(r"\s+id=([\"'])tb-section-\d+\1", "", document, flags=re.I)
    entries: list[tuple[str, str]] = []

    def identify_heading(match: re.Match[str]) -> str:
        attributes = re.sub(
            r"\s+id=(?:\"[^\"]*\"|'[^']*'|[^\s>]+)",
            "",
            match.group(1) or "",
            flags=re.I,
        )
        label = html.unescape(re.sub(r"<[^>]+>", "", match.group(2)))
        label = " ".join(label.split())
        if not label or label.casefold() in {
            "bluf / tl;dr",
            "bluf/tl;dr",
            "bottom line",
            "tl;dr",
        }:
            return match.group(0)
        section_id = f"tb-section-{len(entries) + 1}"
        entries.append((section_id, label[:80]))
        return f'<h2{attributes} id="{section_id}">{match.group(2)}</h2>'

    document = re.sub(r"<h2(\s[^>]*)?>([\s\S]*?)</h2\s*>", identify_heading, document, flags=re.I)
    if len(entries) < 2:
        document = re.sub(r'\s+id="tb-section-\d+"', "", document, flags=re.I)
        return f'<div class="tb-page tb-page--plain"><div class="tb-content">{document}</div></div>'

    links = "".join(
        f'<a href="#{section_id}">{html.escape(label)}</a>' for section_id, label in entries
    )
    return (
        '<div class="tb-page"><aside class="tb-sidebar">'
        '<div class="tb-brand">Turnbrief</div>'
        f'<nav class="tb-toc" aria-label="Report sections">{links}</nav>'
        f'</aside><div class="tb-content">{document}</div></div>'
    )


def _set_repository_name(document: str, repository_name: str) -> str:
    document = re.sub(
        r"<p\b(?=[^>]*\bclass=(?:\"[^\"]*\btb-repo\b[^\"]*\"|'[^']*\btb-repo\b[^']*'))"
        r"[^>]*>[\s\S]*?</p\s*>",
        "",
        document,
        flags=re.I,
    )
    label = f'<p class="tb-repo">Repository · {html.escape(repository_name.strip())}</p>'
    if re.search(r"<h1(?:\s[^>]*)?>", document, flags=re.I):
        return re.sub(
            r"(<h1(?:\s[^>]*)?>)",
            lambda match: f"{label}{match.group(1)}",
            document,
            count=1,
            flags=re.I,
        )
    return f"{label}{document}"


def sanitize_report(
    value: str,
    max_bytes: int = 2_000_000,
    repository_name: str | None = None,
) -> str:
    if len(value.encode("utf-8")) > max_bytes:
        raise ValueError(f"Reviewer HTML exceeds {max_bytes} bytes")
    document = _extract_document(value)
    title, styles, document = _document_parts(document)
    document = re.sub(
        r"\s(?:href|src|xlink:href)\s*=\s*([\"'])(?:https?:|//|javascript:)[\s\S]*?\1",
        "",
        document,
        flags=re.I,
    )
    cleaned = nh3.clean(
        document,
        tags=ALLOWED_TAGS - {"html", "head", "title", "style", "body"},
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes={"data"},
        clean_content_tags={"script", "form", "iframe", "object", "embed", "template"},
        link_rel=None,
    )
    cleaned = re.sub(
        r"(<a\b[^>]*?)\s+href=([\"'])data:[^\"']*\2",
        r"\1",
        cleaned,
        flags=re.I,
    )
    if repository_name and repository_name.strip():
        cleaned = _set_repository_name(cleaned, repository_name)
    cleaned = re.sub(
        r"<table(\s[^>]*)?>",
        lambda match: (
            '<div class="tb-table-scroll" role="region" aria-label="Scrollable table" tabindex="0">'
            f"<table{match.group(1) or ''}>"
        ),
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(r"</table\s*>", "</table></div>", cleaned, flags=re.I)
    visible = re.sub(r"<[^>]+>", " ", cleaned)
    if len(html.unescape(visible).strip()) < 20:
        raise ValueError("Reviewer output does not contain a meaningful report")
    cleaned = _add_table_of_contents(cleaned)
    csp = f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
    custom_css = "".join(f"<style>{css}</style>" for css in styles)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"{csp}<title>{html.escape(title)}</title>"
        f"{custom_css}<style>{REPORT_BASE_CSS}</style>"
        f"</head><body>{cleaned}</body></html>"
    )


def diagnostic_report(title: str, message: str) -> str:
    return sanitize_report(
        f"""<html><head><title>{html.escape(title)}</title><style>
        body {{ max-width: 760px; margin: 5rem auto; padding: 0 2rem; font: 16px/1.6 system-ui; color: #18181b; }}
        code {{ background: #f4f4f5; padding: .15rem .35rem; border-radius: .25rem; }}
        </style></head><body><main><p>Turnbrief diagnostic</p><h1>{html.escape(title)}</h1>
        <p>{html.escape(message)}</p><p>This report is safe fallback output. The source agent was not affected.</p>
        </main></body></html>"""
    )


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(content)
        os.chmod(temporary, 0o600)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_index(directory: Path, entries: list[tuple[int, str, str]]) -> Path:
    rows = "".join(
        f'<li><a href="{html.escape(filename)}">Turn {sequence}</a> — {html.escape(status)}</li>'
        for sequence, filename, status in entries
    )
    report = sanitize_report(
        f"""<html><head><title>Turnbrief session</title></head><body><main>
        <h1>Turnbrief session</h1><p>Immutable turn briefings, newest publication selected monotonically.</p>
        <ol>{rows}</ol></main></body></html>"""
    )
    path = directory / "index.html"
    atomic_write(path, report)
    return path

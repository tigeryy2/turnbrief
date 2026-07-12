from turnbrief.html_report import REPORT_BASE_CSS, sanitize_report


def test_house_styles_keep_prose_flat_and_timeline_simple() -> None:
    assert ".tb-panel { padding: 0;" in REPORT_BASE_CSS
    assert ".tb-callout { padding: 0 0 0 16px;" in REPORT_BASE_CSS
    assert ".tb-evidence { color: var(--tb-ink);" in REPORT_BASE_CSS
    assert "border-radius: 50%" not in REPORT_BASE_CSS
    assert ".tb-step::before" in REPORT_BASE_CSS
    assert ".tb-timeline::before { content: none; }" in REPORT_BASE_CSS
    assert ".tb-step { position: static;" in REPORT_BASE_CSS
    assert "main { width: min(1000px, 100%);" in REPORT_BASE_CSS
    assert "h1 { max-width: 1000px;" in REPORT_BASE_CSS
    assert ".tb-plan-stage" in REPORT_BASE_CSS
    assert ".tb-flow-node" in REPORT_BASE_CSS
    assert ".tb-compare-unit" in REPORT_BASE_CSS
    assert ".tb-bar-track" in REPORT_BASE_CSS
    assert "tb-toc-label" not in REPORT_BASE_CSS
    assert ".tb-repo {" in REPORT_BASE_CSS


def test_sanitizer_removes_active_and_external_content() -> None:
    dirty = """<!doctype html><html><head><style>@import url(https://evil.test/x);</style></head>
    <body onload=alert(1)><script>alert(1)</script><form><input></form>
    <a href="https://evil.test">external</a><svg><script>alert(2)</script><circle /></svg>
    <h1>Useful report</h1></body></html>"""

    clean = sanitize_report(dirty)

    assert "Content-Security-Policy" in clean
    assert "Useful report" in clean
    assert "<script" not in clean
    assert "<form" not in clean
    assert "onload" not in clean
    assert "https://evil.test" not in clean
    assert "@import" not in clean


def test_data_links_are_removed_but_embedded_images_remain() -> None:
    clean = sanitize_report(
        """<html><body><h1>A meaningful static report</h1>
        <a href="data:text/html,bad">click</a>
        <img src="data:image/png;base64,AAAA" alt="chart"></body></html>"""
    )

    assert "data:text/html" not in clean
    assert "data:image/png;base64,AAAA" in clean


def test_reviewer_meta_refresh_is_removed() -> None:
    clean = sanitize_report(
        """<html><head><meta http-equiv="refresh" content="0;url=https://evil.test">
        <meta charset="utf-8"></head><body><h1>A meaningful report body</h1></body></html>"""
    )

    assert "refresh" not in clean.lower()
    assert "evil.test" not in clean
    assert clean.count("Content-Security-Policy") == 1


def test_sanitizer_builds_one_canonical_styled_document_shell() -> None:
    clean = sanitize_report(
        """<!doctype html><html><head><title>Specific turn title</title>
        <style>.custom { color: rebeccapurple; }</style></head>
        <body><main><h1 class="custom">A meaningful report body</h1></main></body></html>"""
    )

    head, body = clean.split("</head>", 1)
    assert '<html lang="en">' in clean
    assert '<meta charset="utf-8">' in head
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in head
    assert head.count("<title>") == 1
    assert "<title>Specific turn title</title>" in head
    assert "<title>" not in body
    assert REPORT_BASE_CSS in head
    assert ".custom { color: rebeccapurple; }" in head
    assert head.index(".custom { color: rebeccapurple; }") < head.index(REPORT_BASE_CSS)
    assert "<style>" not in body


def test_renderer_sets_repository_line_above_the_report_title() -> None:
    clean = sanitize_report(
        """<html><body><main><header class="tb-header">
        <p class="tb-repo">Repository · incorrect-name</p>
        <h1>A meaningful report title</h1>
        </header></main></body></html>""",
        repository_name="turnbrief",
    )

    assert clean.index('class="tb-repo"') < clean.index("<h1>")
    assert "Repository · turnbrief" in clean
    assert "incorrect-name" not in clean
    assert clean.count('class="tb-repo"') == 1


def test_malformed_style_close_cannot_escape_into_document_head() -> None:
    clean = sanitize_report(
        """<html><head><style>.x{color:red}</style/>
        <meta http-equiv="refresh" content="0;url=https://evil.test"></style></head>
        <body><h1>A meaningful safe report</h1></body></html>"""
    )

    assert "refresh" not in clean.lower()
    assert "evil.test" not in clean
    assert clean.count("Content-Security-Policy") == 1


def test_tables_get_a_scroll_region_without_losing_table_display() -> None:
    clean = sanitize_report(
        """<html><body><h1>A meaningful report body</h1>
        <table><tbody><tr><th>State</th><td>Done</td></tr></tbody></table>
        </body></html>"""
    )

    assert (
        '<div class="tb-table-scroll" role="region" aria-label="Scrollable table" tabindex="0">'
        in clean
    )
    assert "table { width: 100%" in clean
    assert "table { display: block" not in clean


def test_renderer_adds_table_of_contents_for_report_sections() -> None:
    clean = sanitize_report(
        """<html><body><main><h1>A meaningful report</h1>
        <div id="tb-section-1">A colliding reviewer id</div>
        <section class="tb-summary"><h2>BLUF / TL;DR</h2><p>The bottom line.</p></section>
        <h2>What changed</h2><p>The implementation changed.</p>
        <h2>Validation &amp; evidence</h2><p>The checks passed.</p>
        <h2>Next actions</h2><p>Ship it.</p>
        </main></body></html>"""
    )

    assert '<aside class="tb-sidebar">' in clean
    assert '<nav class="tb-toc" aria-label="Report sections">' in clean
    assert "On this page" not in clean
    assert 'href="#tb-section-1">What changed</a>' in clean
    assert 'href="#tb-section-2">Validation &amp; evidence</a>' in clean
    assert '<h2 id="tb-section-3">Next actions</h2>' in clean
    assert 'href="#tb-section-1">BLUF' not in clean
    assert clean.count('id="tb-section-1"') == 1
    assert '<div class="tb-content">' in clean


def test_renderer_omits_empty_table_of_contents() -> None:
    clean = sanitize_report(
        """<html><body><main><h1>A meaningful short report</h1>
        <p>There are no separate sections in this diagnostic.</p></main></body></html>"""
    )

    body = clean.split("</head>", 1)[1]
    assert "tb-sidebar" not in body
    assert '<div class="tb-page tb-page--plain">' in body

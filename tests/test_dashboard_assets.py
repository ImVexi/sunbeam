"""Static checks for the web dashboard wiring.

The renderer itself is covered by `node --test tests/test_dashboard_model.mjs`;
these checks catch the integration mistakes pytest can see: a page that is not
registered, an asset that is missing, or a CDN dependency sneaking in.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "app" / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")


def dashboard_markup() -> str:
    return INDEX.split('id="page-dashboard"', 1)[1].split('id="view-display"', 1)[0]


def test_dashboard_page_is_registered_once_and_has_a_section():
    assert INDEX.count('id="page-dashboard"') == 1
    # The dashboard is a block of the Live view; the dock reaches it through "live".
    assert INDEX.count('data-block="dashboard"') == 1
    assert INDEX.count('data-page="live"') == 1  # the dock item
    section = dashboard_markup()
    assert 'id="dash-svg"' in section
    assert 'id="dash-canvas"' in section
    assert 'id="dash-table-body"' in section
    assert "<table" in section


def test_dashboard_assets_are_local_and_present():
    for relative in ("css/dashboard.css", "js/dashboard/model.js",
                     "js/pages/dashboard.js"):
        assert (WEB / relative).is_file(), relative
        assert relative in INDEX, relative
    assert 'href="css/dashboard.css"' in INDEX
    assert "http://" not in (WEB / "css" / "dashboard.css").read_text(encoding="utf-8")
    assert "https://" not in (WEB / "css" / "dashboard.css").read_text(encoding="utf-8")
    for relative in ("js/dashboard/model.js", "js/pages/dashboard.js"):
        body = (WEB / relative).read_text(encoding="utf-8")
        assert "https://" not in body
        assert "http://www.w3.org/2000/svg" in body or "http://www.w3.org/2000/svg" in (
            WEB / "js" / "pages" / "dashboard.js").read_text(encoding="utf-8")


def test_dashboard_has_no_refresh_control_or_inline_handlers():
    lowered = dashboard_markup().lower()
    assert "refresh" not in lowered
    assert "onclick=" not in lowered


def test_dashboard_exposes_an_accessible_table_and_motion_toggle():
    section = dashboard_markup()
    assert "<caption>" in section
    assert 'scope="col"' in section
    assert 'id="dash-motion"' in section
    assert 'type="checkbox"' in section


def test_phone_layout_collapses_the_map_to_the_list():
    css = (WEB / "css" / "dashboard.css").read_text(encoding="utf-8")
    mobile = css.split("@media (max-width: 700px)", 1)[1]
    assert ".dash-stage" in mobile
    assert "display: none" in mobile
    assert "data-label" in mobile

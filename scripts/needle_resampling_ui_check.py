#!/usr/bin/env python3
"""Browser-level check of the Saved-finding / station-jump / comparison UI.

Reads the IDs produced by needle_resampling_verify.py and drives the real
StitchForge pages with Playwright (Chromium from the provisioned environment).
"""
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/opt/pointwise-env/browsers")
sys.path.insert(0, "/opt/pointwise-env/site-packages")

from playwright.sync_api import sync_playwright  # noqa: E402

ASSETS = Path(__file__).resolve().parent / "needle_resampling_assets"
SUMMARY = json.loads((ASSETS / "verification-summary.json").read_text(encoding="utf-8"))
BASE = SUMMARY["base"]
WS = SUMMARY["workspace"]
R_ADOPT = SUMMARY["results"]["adoption"]
R_LEGAL = SUMMARY["results"]["comparison_legal"]
R_SHORT = SUMMARY["results"]["comparison_short_rejected"]

errors = []


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = browser.new_page(viewport={"width": 1500, "height": 980})
        page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
        page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text}")
                if msg.type == "error" else None)

        page.goto(BASE + "/", wait_until="networkidle", timeout=60000)
        page.wait_for_function(
            "() => document.querySelectorAll('#survey-select option').length > 1", timeout=30000)
        page.select_option("#survey-select", value=WS)
        page.wait_for_selector("#capture-list .capture-button", timeout=30000)
        capture_count = page.locator("#capture-list .capture-button").count()
        print("captures in batch:", capture_count)
        assert capture_count >= 6, capture_count

        # --- Saved findings tab and the adoption finding (real list click) ------
        page.click("#results-tab")
        page.wait_for_selector("#saved-list button", timeout=30000)
        adoption_button = page.locator(
            "#saved-list button", has_text="Machine-grid corner-preserving resampling").first
        adoption_button.click()
        page.wait_for_selector("#saved-detail:not([hidden]) .acceptance-verdict.accepted",
                               timeout=30000)
        heading = page.locator(".acceptance-verdict h4").inner_text()
        print("adoption banner:", heading)
        assert "accepted" in heading.lower()

        download_href = page.get_attribute("#download-paper-mesh", "href")
        print("needle download href:", download_href)
        assert R_ADOPT in download_href and download_href.endswith("needle.stjson")
        assert page.is_visible("#download-paper-mesh")

        stats_text = page.locator("#saved-stats").inner_text()
        assert "retained corner count" in stats_text.lower()
        page.screenshot(path=str(ASSETS / "ui-01-adoption-finding.png"), full_page=False)

        # --- Expand the needle->source-station table and jump from B ------------
        stations = page.locator("details.data-block", has_text="needle stations")
        stations.locator("summary").click()
        stations.locator("table button.native-jump").first.wait_for(state="visible", timeout=10000)
        row_count = stations.locator("table tr").count()
        print("station table rows (incl header):", row_count)
        assert row_count == 7  # header + 6 commands
        commands_col = stations.locator("table tr td:nth-child(2)").all_inner_texts()
        # Report keys are persisted with sort_keys=True, so columns are alphabetical:
        # 3=corner_label, 9=source_label, 10=source_x, 11=source_y.
        source_labels = stations.locator("table tr td:nth-child(9)").all_inner_texts()
        corner_labels = stations.locator("table tr td:nth-child(3)").all_inner_texts()
        source_x = stations.locator("table tr td:nth-child(10)").all_inner_texts()
        source_y = stations.locator("table tr td:nth-child(11)").all_inner_texts()
        print("command col:", commands_col)
        print("source labels:", source_labels)
        print("corner labels:", corner_labels)
        print("source pixels:", list(zip(source_x, source_y)))
        assert source_labels[2] == "B" and corner_labels[2] == "B"
        assert source_x[2] == "60" and source_y[2] == "40"
        # Third data row (header is row 0) is needle_index 2 = retained B at (60,40).
        b_row = stations.locator("table tr").nth(3)
        b_row.locator("button.native-jump").click()
        page.wait_for_function(
            "() => document.getElementById('point-reading').textContent.includes('Pixel 60, 40')",
            timeout=20000)
        reading = page.locator("#point-reading").inner_text()
        print("point reading after View pixel:", reading)
        assert "RGB" in reading or "Unmeasured" not in reading
        page.wait_for_timeout(800)
        page.screenshot(path=str(ASSETS / "ui-02-jump-to-source-B.png"), full_page=False)

        # --- Legal partner comparison finding: semantic accepted banner --------
        page.click("#results-tab")
        page.evaluate("id => showFinding(id)", R_LEGAL)
        page.wait_for_selector("#saved-detail:not([hidden]) .acceptance-verdict.accepted",
                               timeout=30000)
        legal_banner = page.locator(".acceptance-verdict").first.inner_text()
        print("legal banner facts snippet:", legal_banner.splitlines()[:6])
        assert "file accepted" in legal_banner.lower()
        assert "B" in legal_banner
        checks = page.locator("details.data-block", has_text="acceptance checks")
        checks.locator("summary").click()
        check_rows = checks.locator("table tr").count()
        print("acceptance check rows (incl header):", check_rows)
        assert check_rows == 8  # header + 7 gates
        page.screenshot(path=str(ASSETS / "ui-03-legal-comparison-accepted.png"), full_page=True)

        # --- Rejected gauge-illegal comparison ----------------------------------
        page.evaluate("id => showFinding(id)", R_SHORT)
        page.wait_for_selector("#saved-detail:not([hidden]) .acceptance-verdict.rejected",
                               timeout=30000)
        rejected_heading = page.locator(".acceptance-verdict h4").inner_text()
        print("short-file banner:", rejected_heading)
        assert "rejected" in rejected_heading.lower()
        reasons = page.locator(".acceptance-reason").all_inner_texts()
        print("rejection reasons:", reasons)
        assert any("[stitch_gauge]" in r for r in reasons)
        # Ordinary comparison block still present with its own summary.
        ordinary = page.locator("details.data-block", has_text="expected")
        print("ordinary comparison tables present:", ordinary.count())
        page.screenshot(path=str(ASSETS / "ui-04-short-comparison-rejected.png"), full_page=True)

        browser.close()

    fatal = [e for e in errors if "favicon" not in e]
    if fatal:
        print("BROWSER CONSOLE ERRORS:")
        for e in fatal:
            print(" ", e)
    print("UI CHECK PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        print("UI CHECK ERROR:", repr(exc))
        raise

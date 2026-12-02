#!/usr/bin/env python3
"""Drive the tool-rail form exactly as the commission owner would:
select the work-order capture, choose Independent needle-file comparison, pick the
partner re-split capture as the second capture, paste the work-card commission in
Advanced parameters and press Save finding.  Verify the newly saved finding shows
the semantic acceptance verdict in the UI.
"""
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/opt/pointwise-env/browsers")
sys.path.insert(0, "/opt/pointwise-env/site-packages")

from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "needle_resampling_assets"
SUMMARY = json.loads((ASSETS / "verification-summary.json").read_text(encoding="utf-8"))
CARD = json.loads(Path("/workspace/data/needle-resampling-inputs/work-card.json").read_text(encoding="utf-8"))
BASE = SUMMARY["base"]
WS = SUMMARY["workspace"]
C_WO = SUMMARY["captures"]["work_order"]
C_LEGAL = SUMMARY["captures"]["partner_legal"]


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = browser.new_page(viewport={"width": 1500, "height": 980})
        page.goto(BASE + "/", wait_until="networkidle", timeout=60000)
        page.wait_for_function("() => document.querySelectorAll('#survey-select option').length > 1",
                               timeout=30000)
        page.select_option("#survey-select", value=WS)
        page.wait_for_selector("#capture-list .capture-button", timeout=30000)

        # Make the work-order capture the active capture (the first rail item).
        wo_button = page.locator("#capture-list .capture-button", has_text="WO-239").first
        wo_button.click()
        page.wait_for_function(
            "() => document.getElementById('capture-name').textContent.includes('WO-239')",
            timeout=15000)
        page.wait_for_timeout(1200)
        print("active capture:", page.locator("#capture-name").inner_text()[:80])

        page.select_option("#operation", value="needle-repeat")
        page.wait_for_selector("#secondary", timeout=10000)
        secondary_values = page.locator("#secondary option").all_inner_texts()
        print("secondary choices:", secondary_values)
        page.select_option("#secondary", value=C_LEGAL)
        advanced_details = page.locator("details", has=page.locator("#advanced"))
        advanced_details.locator("summary").click()
        page.locator("#advanced").wait_for(state="visible", timeout=5000)
        page.fill("#advanced", json.dumps({"work_card": CARD, "required_corner_labels": ["B"]}))

        # Confirm the request body the form will build.
        body = page.evaluate("() => inputForMeasurement(true)")
        print("form body operation:", body["operation"], "captures:", body["captures"])
        assert body["operation"] == "needle-repeat"
        assert body["captures"] == [C_WO, C_LEGAL]
        assert body["params"]["required_corner_labels"] == ["B"]

        page.click("#save")
        page.wait_for_selector("#saved-detail:not([hidden]) .acceptance-verdict.accepted",
                               timeout=90000)
        title = page.locator("#saved-title").inner_text()
        banner = page.locator("#saved-detail .acceptance-verdict h4").inner_text()
        info = page.locator("#saved-info").inner_text()
        print("saved title:", title)
        print("banner:", banner)
        print("saved info:", info[:160])
        assert title == "Independent needle-file comparison"
        assert "accepted" in banner.lower()
        assert "Partner · legal re-split" in info
        page.wait_for_timeout(1000)
        page.screenshot(path=str(ASSETS / "ui-05-interactive-comparison-save.png"), full_page=False)
        browser.close()
    print("INTERACTIVE UI FLOW PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        print("INTERACTIVE UI ERROR:", repr(exc))
        raise

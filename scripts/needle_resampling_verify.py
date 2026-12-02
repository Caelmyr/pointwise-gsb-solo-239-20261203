#!/usr/bin/env python3
"""End-to-end verification for the GSB-239 synthetic badge needle-resampling commission.

Runs against a live StitchForge service using only the public HTTP API (the same
routes the browser uses).  It:

1. creates a batch and uploads ``original.stjson`` + ``source-support.png`` as the
   commissioned work order;
2. calls the new ``machine-resample`` operation with the public work-card and saves
   the finding (the adopted sequence);
3. downloads ``/api/results/<id>/needle.stjson`` and proves it is exactly the saved
   adoption, then re-imports that download as a capture ("download and reopen");
4. builds partner deliveries (legal re-split with different needle count, a
   gauge-illegal file that keeps the 0.4 mm corner leg, an over-cut deviation
   file, and a C-anchored alternative) and runs the ORIGINAL
   ``needle-repeat`` Independent needle-file comparison with the work card;
5. checks semantic acceptance/rejection against real commands and real support,
   while the ordinary index-by-index comparison output remains present;
6. exercises the missing-independent-support evidence path;
7. checks Reproduce from captures for the saved findings.

Usage: python3 scripts/needle_resampling_verify.py [--base URL] [--inputs DIR]
       [--assets DIR]
Stdlib only; safe to run with ``python3 -I``.
"""
import argparse
import json
import os
import sys
import uuid
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

SCHEMA = "stitchforge-needle-v1"
ART_SHA = "5ff4e8e75c1548fcfb5c5bd0971529ea70e8ba76ffada393d0ec22a2a24da9d7"

ADOPTED_EXPECTED = [
    {"x_mm": 2.0, "y_mm": 4.0, "command": "jump", "thread": 0},
    {"x_mm": 3.6, "y_mm": 4.0, "command": "stitch", "thread": 0},
    {"x_mm": 6.0, "y_mm": 4.0, "command": "stitch", "thread": 0},
    {"x_mm": 6.5, "y_mm": 4.4, "command": "stitch", "thread": 0},
    {"x_mm": 8.1, "y_mm": 4.4, "command": "stitch", "thread": 0},
    {"x_mm": 10.0, "y_mm": 4.4, "command": "stitch", "thread": 0},
]


def needle_doc(commands, source_sha=ART_SHA):
    return {
        "schema": SCHEMA, "width": 160, "height": 100, "mm_per_pixel": 0.1,
        "synthetic": True, "source_sha256": source_sha, "commands": commands,
        "semantics": "Absolute millimetre needle positions. Jump raises the needle. "
                     "Stitch sews from the preceding position. Y increases down.",
    }


PARTNER_LEGAL = needle_doc([
    {"x_mm": 2.0, "y_mm": 4.0, "command": "jump", "thread": 0},
    {"x_mm": 2.8, "y_mm": 4.0, "command": "stitch", "thread": 0},
    {"x_mm": 3.8, "y_mm": 4.0, "command": "stitch", "thread": 0},
    {"x_mm": 4.8, "y_mm": 4.0, "command": "stitch", "thread": 0},
    {"x_mm": 6.0, "y_mm": 4.0, "command": "stitch", "thread": 0},
    {"x_mm": 6.5, "y_mm": 4.4, "command": "stitch", "thread": 0},
    {"x_mm": 7.3, "y_mm": 4.4, "command": "stitch", "thread": 0},
    {"x_mm": 8.3, "y_mm": 4.4, "command": "stitch", "thread": 0},
    {"x_mm": 9.2, "y_mm": 4.4, "command": "stitch", "thread": 0},
    {"x_mm": 10.0, "y_mm": 4.4, "command": "stitch", "thread": 0},
])

PARTNER_DEVIATION_BAD = needle_doc([
    {"x_mm": 2.0, "y_mm": 4.0, "command": "jump", "thread": 0},
    {"x_mm": 4.0, "y_mm": 4.0, "command": "stitch", "thread": 0},
    {"x_mm": 6.0, "y_mm": 4.0, "command": "stitch", "thread": 0},
    {"x_mm": 7.0, "y_mm": 4.4, "command": "stitch", "thread": 0},
    {"x_mm": 8.5, "y_mm": 4.4, "command": "stitch", "thread": 0},
    {"x_mm": 10.0, "y_mm": 4.4, "command": "stitch", "thread": 0},
])

PARTNER_C_ANCHORED = needle_doc([
    {"x_mm": 2.0, "y_mm": 4.0, "command": "jump", "thread": 0},
    {"x_mm": 3.7, "y_mm": 4.0, "command": "stitch", "thread": 0},
    {"x_mm": 5.5, "y_mm": 4.0, "command": "stitch", "thread": 0},
    {"x_mm": 6.0, "y_mm": 4.4, "command": "stitch", "thread": 0},
    {"x_mm": 8.0, "y_mm": 4.4, "command": "stitch", "thread": 0},
    {"x_mm": 10.0, "y_mm": 4.4, "command": "stitch", "thread": 0},
])


class Client:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.passes = []
        self.fails = []

    def check(self, name, condition, detail=""):
        (self.passes if condition else self.fails).append(name)
        print(("PASS " if condition else "FAIL ") + name + ((" — " + detail) if detail and not condition else ""))
        if not condition:
            raise AssertionError(name + " " + detail)

    def request(self, method, path, body=None, timeout=300):
        data = json.dumps(body).encode() if body is not None else None
        req = Request(self.base + path, data=data, method=method,
                      headers={"Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=timeout) as response:
                raw = response.read()
                status = response.status
        except HTTPError as error:
            raw = error.read()
            status = error.code
        if status >= 400:
            raise RuntimeError(f"{method} {path} -> {status}: {raw[:800].decode('utf-8', 'replace')}")
        return status, (json.loads(raw) if raw[:1] in (b"{", b"[") else raw)

    def multipart(self, path, fields, files, timeout=180):
        boundary = "----sfverify" + uuid.uuid4().hex
        body = bytearray()
        for key, value in fields.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n"
                     f"{value}\r\n").encode("utf-8")
        for field_name, (filename, data, content_type) in files.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; "
                     f"filename=\"{filename}\"\r\nContent-Type: {content_type}\r\n\r\n").encode("utf-8")
            body += data + b"\r\n"
        body += f"--{boundary}--\r\n".encode("utf-8")
        req = Request(self.base + path, data=bytes(body), method="POST",
                      headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        try:
            with urlopen(req, timeout=timeout) as response:
                raw = response.read()
                status = response.status
        except HTTPError as error:
            raw = error.read()
            status = error.code
        if status >= 400:
            raise RuntimeError(f"multipart {path} -> {status}: {raw[:1200].decode('utf-8', 'replace')}")
        return json.loads(raw)

    def upload_stjson(self, ws_id, filename, data, name, support=None, kind="needle_file"):
        files = {"photo": (filename, data, "application/json")}
        if support is not None:
            files["support"] = ("source-support.png", support, "image/png")
        fields = {"name": name, "mm_per_pixel": "0.1", "specimen_kind": kind,
                  "instrument": "GSB-239 synthetic verification", "orientation": "upright",
                  "light_mode": "reflected", "specimen_part": "front", "synthetic": "true"}
        return self.multipart(f"/api/workspaces/{ws_id}/captures", fields, files)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=os.getenv("STITCHFORGE_BASE", "http://127.0.0.1:20642"))
    parser.add_argument("--inputs", default="/workspace/data/needle-resampling-inputs")
    parser.add_argument("--assets", default="/workspace/scripts/needle_resampling_assets")
    args = parser.parse_args()
    inputs = Path(args.inputs)
    assets = Path(args.assets)
    assets.mkdir(parents=True, exist_ok=True)

    card = json.loads((inputs / "work-card.json").read_text(encoding="utf-8"))
    original_bytes = (inputs / "original.stjson").read_bytes()
    support_bytes = (inputs / "source-support.png").read_bytes()
    (assets / "partner-legal-resplit.stjson").write_text(
        json.dumps(PARTNER_LEGAL, ensure_ascii=False, indent=2), encoding="utf-8")
    (assets / "partner-deviation-bad.stjson").write_text(
        json.dumps(PARTNER_DEVIATION_BAD, ensure_ascii=False, indent=2), encoding="utf-8")
    (assets / "partner-corner-C.stjson").write_text(
        json.dumps(PARTNER_C_ANCHORED, ensure_ascii=False, indent=2), encoding="utf-8")

    cli = Client(args.base)
    _, health = cli.request("GET", "/health")
    cli.check("service health", health.get("status") == "ready", str(health))
    _, tools = cli.request("GET", "/api/tools")
    cli.check("new operation registered", "machine-resample" in tools["tools"],
              "machine-resample missing from /api/tools")

    # ---- Main work-order batch -------------------------------------------------
    _, ws = cli.request("POST", "/api/workspaces",
                        {"title": "GSB-239 · Synthetic badge corner resampling",
                         "location": str(inputs)})
    ws_id = ws["id"]
    wo = cli.upload_stjson(ws_id, "original.stjson", original_bytes,
                           "WO-239 · 工单原路 original.stjson + source-support",
                           support=support_bytes, kind="design")
    c_wo = wo["id"]
    cli.check("work order capture ingested with support",
              wo["measurement"]["support_sha256"] is not None
              and abs(wo["measurement"]["mm_per_pixel"] - 0.1) < 1e-9
              and wo["width"] == 160 and wo["height"] == 100,
              json.dumps(wo["measurement"], ensure_ascii=False)[:400])

    c_legal = cli.upload_stjson(ws_id, "partner-legal-resplit.stjson",
                                (assets / "partner-legal-resplit.stjson").read_bytes(),
                                "Partner · legal re-split, 10 needles")["id"]
    c_dev = cli.upload_stjson(ws_id, "partner-deviation-bad.stjson",
                              (assets / "partner-deviation-bad.stjson").read_bytes(),
                              "Partner · over-cut bridge beyond deviation")["id"]
    c_c = cli.upload_stjson(ws_id, "partner-corner-C.stjson",
                            (assets / "partner-corner-C.stjson").read_bytes(),
                            "Partner · C-anchored alternative adoption")["id"]
    c_short = cli.upload_stjson(ws_id, "original.stjson", original_bytes,
                               "Partner · raw path keeping the 0.4 mm corner leg")["id"]

    # ---- The adopted machine resampling, saved as a Finding ---------------------
    _, saved = cli.request("POST", f"/api/workspaces/{ws_id}/measure", {
        "operation": "machine-resample", "captures": [c_wo],
        "params": {"work_card": card}, "save": True})
    r_adopt = saved["id"]
    rep = saved["report"]
    acc = rep["acceptance"]
    cli.check("adoption finding saved", saved["operation"] == "machine-resample" and bool(r_adopt))
    cli.check("adoption self-acceptance passes all gates", acc["accepted"] is True,
              json.dumps(acc, ensure_ascii=False)[:900])
    cli.check("adoption keeps B and drops C",
              rep["adoption"]["retained_corners"] == ["B"]
              and rep["adoption"]["dropped_corners"] == ["C"],
              json.dumps(rep["adoption"], ensure_ascii=False)[:500])
    cli.check("adopted command sequence is the planned continuous line",
              rep["commands"] == ADOPTED_EXPECTED,
              json.dumps(rep["commands"], ensure_ascii=False))
    cli.check("adoption gauge/deviation numbers",
              abs(acc["shortest_stitch_mm"] - 0.640312) < 1e-4
              and abs(acc["maximum_deviation_mm"] - 0.312348) < 1e-4
              and acc["gauge_violation_count"] == 0 and acc["grid_violation_count"] == 0)
    station_b = next(r for r in rep["needle_stations"] if r["corner_label"] == "B"
                     or (r["source_x"] == 60 and r["source_y"] == 40 and r["needle_index"] == 2))
    cli.check("station table maps B needle back to source pixel (60,40)",
              station_b["source_x"] == 60 and station_b["source_y"] == 40
              and station_b["source_label"] == "B", json.dumps(station_b))

    _, downloaded = cli.request("GET", f"/api/results/{r_adopt}/needle.stjson")
    (assets / "adopted.stjson").write_text(json.dumps(downloaded, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
    cli.check("downloaded needle.stjson is the adopted sequence",
              downloaded["schema"] == SCHEMA and downloaded["commands"] == ADOPTED_EXPECTED
              and downloaded["width"] == 160 and downloaded["height"] == 100
              and abs(downloaded["mm_per_pixel"] - 0.1) < 1e-9)
    _, reproduce_adopt = cli.request("POST", f"/api/results/{r_adopt}/reproduce", {})
    cli.check("adoption finding reproduces exactly", reproduce_adopt["match"] is True,
              json.dumps(reproduce_adopt)[:500])

    # Reopen the downloaded adoption as a new capture in the same batch.
    c_adopt = cli.upload_stjson(ws_id, "adopted.stjson",
                                (assets / "adopted.stjson").read_bytes(),
                                "Adopted download · reopened adopted.stjson")["id"]

    # ---- Original Independent needle-file comparison: legal re-split ------------
    _, cmp_legal = cli.request("POST", f"/api/workspaces/{ws_id}/measure", {
        "operation": "needle-repeat", "captures": [c_wo, c_legal],
        "params": {"work_card": card, "required_corner_labels": ["B"]}, "save": True})
    r_legal = cmp_legal["id"]
    rl = cmp_legal["report"]
    cli.check("ordinary exact-command comparison still runs and differs on count",
              rl["matches"] is False and rl["different_commands"] > 0
              and "examples" in rl and "scope" in rl,
              f"matches={rl.get('matches')} diff={rl.get('different_commands')}")
    la = rl["acceptance"]
    cli.check("partner re-split with different count/intermediates is accepted",
              la["evaluated"] is True and la["accepted"] is True
              and la["retained_corner_labels"] == ["B"]
              and la["gauge_violation_count"] == 0
              and la["grid_violation_count"] == 0
              and la["order_violation_count"] == 0
              and la["support_unobserved_samples"] == 0,
              json.dumps(la, ensure_ascii=False)[:1000])
    cli.check("legal comparison retains the ordinary comparison payload",
              rl["expected"]["commands"] == 4 and rl["returned"]["commands"] == 10)
    _, reproduce_legal = cli.request("POST", f"/api/results/{r_legal}/reproduce", {})
    cli.check("legal comparison finding reproduces exactly", reproduce_legal["match"] is True)

    # The reopened downloaded adoption itself passes the same comparison.
    _, cmp_reopen = cli.request("POST", f"/api/workspaces/{ws_id}/measure", {
        "operation": "needle-repeat", "captures": [c_wo, c_adopt],
        "params": {"work_card": card, "required_corner_labels": ["B"]}, "save": True})
    cli.check("downloaded-and-reopened adoption is accepted by the comparison",
              cmp_reopen["report"]["acceptance"]["accepted"] is True,
              json.dumps(cmp_reopen["report"]["acceptance"], ensure_ascii=False)[:600])

    # ---- Negative: raw file with the 0.4 mm short corner stitch ------------------
    _, cmp_short = cli.request("POST", f"/api/workspaces/{ws_id}/measure", {
        "operation": "needle-repeat", "captures": [c_wo, c_short],
        "params": {"work_card": card, "required_corner_labels": ["B"]}, "save": True})
    rs = cmp_short["report"]
    sa = rs["acceptance"]
    gauge_check = next(c for c in rs["acceptance_checks"] if c["check_id"] == "stitch_gauge")
    short_violation = next((v for v in gauge_check["violations"]
                           if abs(v["length_mm"] - 0.4) < 1e-6 and v.get("too_short")), None)
    long_violations = [v for v in gauge_check["violations"] if v.get("too_long")]
    cli.check("gauge-illegal corner file is rejected semantically (0.4 mm short leg + 4 mm runs)",
              sa["accepted"] is False and sa["gauge_violation_count"] == 3
              and gauge_check["ok"] is False and short_violation is not None
              and len(long_violations) == 2,
              json.dumps(sa, ensure_ascii=False)[:900])
    cli.check("the same raw bytes still match the ordinary per-command comparison",
              rs["matches"] is True and rs["different_commands"] == 0,
              f"matches={rs.get('matches')} diff={rs.get('different_commands')}")
    cli.check("rejection reason names the gauge gate",
              any("[stitch_gauge]" in reason for reason in sa["reasons"]),
              json.dumps(sa["reasons"], ensure_ascii=False))

    # ---- Negative: visually plausible but over-cut bridge ------------------------
    _, cmp_dev = cli.request("POST", f"/api/workspaces/{ws_id}/measure", {
        "operation": "needle-repeat", "captures": [c_wo, c_dev],
        "params": {"work_card": card, "required_corner_labels": ["B"]}, "save": True})
    da = cmp_dev["report"]["acceptance"]
    dev_check = next(c for c in cmp_dev["report"]["acceptance_checks"]
                     if c["check_id"] == "order_deviation")
    cli.check("over-cut file exceeding 0.35 mm deviation is rejected",
              da["accepted"] is False and da["deviation_violation_count"] >= 1
              and dev_check["ok"] is False
              and da["maximum_deviation_mm"] > 0.35,
              json.dumps(da, ensure_ascii=False)[:800])

    # ---- Policy sensitivity: C-anchored file is physically valid but is not the
    #      selected B adoption; under a C pin set it is accepted ------------------
    _, cmp_c_b = cli.request("POST", f"/api/workspaces/{ws_id}/measure", {
        "operation": "needle-repeat", "captures": [c_wo, c_c],
        "params": {"work_card": card, "required_corner_labels": ["B"]}, "save": False})
    cba = cmp_c_b["report"]["acceptance"]
    corner_policy_check = next(c for c in cmp_c_b["report"]["acceptance_checks"]
                               if c["check_id"] == "adopted_corners")
    cli.check("C-anchored alternative fails the selected B adoption promise",
              cba["accepted"] is False and cba["checks_failed"] == ["adopted_corners"]
              and corner_policy_check["missing_required_labels"] == ["B"],
              json.dumps(cba, ensure_ascii=False)[:700])
    _, cmp_c_c = cli.request("POST", f"/api/workspaces/{ws_id}/measure", {
        "operation": "needle-repeat", "captures": [c_wo, c_c],
        "params": {"work_card": card, "required_corner_labels": ["C"]}, "save": False})
    cca = cmp_c_c["report"]["acceptance"]
    cli.check("same C-anchored file is accepted when C is the adopted corner",
              cca["accepted"] is True and cca["retained_corner_labels"] == ["C"],
              json.dumps(cca, ensure_ascii=False)[:700])

    # ---- Missing independent original measurement support -----------------------
    _, ws2 = cli.request("POST", "/api/workspaces",
                         {"title": "GSB-239 · Missing support evidence check", "location": ""})
    ws2_id = ws2["id"]
    wo_nosup = cli.upload_stjson(ws2_id, "original.stjson", original_bytes,
                                 "WO-no-support · original.stjson without source-support")
    c_legal2 = cli.upload_stjson(ws2_id, "partner-legal-resplit.stjson",
                                 (assets / "partner-legal-resplit.stjson").read_bytes(),
                                 "Partner · legal re-split")["id"]
    _, cmp_nosup = cli.request("POST", f"/api/workspaces/{ws2_id}/measure", {
        "operation": "needle-repeat", "captures": [wo_nosup["id"], c_legal2],
        "params": {"work_card": card, "required_corner_labels": ["B"]}, "save": True})
    na = cmp_nosup["report"]["acceptance"]
    sup_check = next(c for c in cmp_nosup["report"]["acceptance_checks"]
                    if c["check_id"] == "original_support")
    cli.check("missing original support is flagged as missing evidence and withholds acceptance",
              na["accepted"] is False
              and "original_support" in na["checks_missing_evidence"]
              and sup_check["status"] == "missing_evidence"
              and any("support" in reason.lower() for reason in na["reasons"]),
              json.dumps(na, ensure_ascii=False)[:900])

    summary = {
        "base": args.base,
        "workspace": ws_id, "workspace_title": "GSB-239 · Synthetic badge corner resampling",
        "captures": {"work_order": c_wo, "partner_legal": c_legal, "partner_short": c_short,
                     "partner_deviation_bad": c_dev, "partner_c_alternative": c_c,
                     "adopted_reopened": c_adopt},
        "results": {"adoption": r_adopt, "comparison_legal": r_legal,
                    "comparison_reopened_adoption": cmp_reopen["id"],
                    "comparison_short_rejected": cmp_short["id"],
                    "comparison_deviation_rejected": cmp_dev["id"],
                    "comparison_missing_support": cmp_nosup["id"]},
        "adopted_commands": rep["commands"],
        "adoption_decision": rep["adoption"]["decision"],
        "acceptance_adoption": acc,
        "acceptance_legal": rl["acceptance"],
        "acceptance_short": sa,
        "acceptance_deviation": da,
        "acceptance_missing_support": na,
        "passed": len(cli.passes), "failed": len(cli.fails),
        "pass_names": cli.passes, "fail_names": cli.fails,
    }
    (assets / "verification-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nALL {len(cli.passes)} CHECKS PASSED; summary -> {assets / 'verification-summary.json'}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # noqa: BLE001
        print(f"VERIFICATION ERROR: {error}", file=sys.stderr)
        sys.exit(1)

"""Automated tests for the Export Container Tracker CLI & Excel batch toolkit."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from openpyxl import Workbook, load_workbook

from container_tracker.cache import TrackingCache
from container_tracker.cli import main as cli_main
from container_tracker.dcsa import normalize_dcsa_events, summarize_dcsa_tracking
from container_tracker.excel_io import create_input_template, process_excel_batch, read_input_excel
from container_tracker.iso6346 import (
    compute_iso6346_check_digit,
    detect_carrier,
    get_carrier_tracking_url,
    validate_container_number,
)
from container_tracker.providers import (
    ApiKeyDcsaProvider,
    OAuthDcsaProvider,
    Terminal49Provider,
)
from container_tracker.service import ContainerTrackingService


def test_iso6346_validation_and_detection() -> None:
    assert compute_iso6346_check_digit("MSKU907032") == 3
    valid = validate_container_number(" msku-9070323 ")
    assert valid.is_valid is True
    assert valid.normalized == "MSKU9070323"

    invalid = validate_container_number("MSCU1234567")
    assert invalid.is_valid is False
    assert invalid.expected_check_digit == 6
    assert invalid.actual_check_digit == 7

    assert detect_carrier("HLXU1234561")[0] == "HAPAG_LLOYD"
    assert detect_carrier("TRLU1234560")[0] == "LEASED"
    assert detect_carrier("TRLU1234560", "cma cgm")[0] == "CMA_CGM"
    assert "maersk.com/tracking/MSKU9070323" in get_carrier_tracking_url("MAERSK", "MSKU9070323")


def test_dcsa_normalization_prefers_latest_actual_and_extracts_eta() -> None:
    payload = [
        {
            "eventType": "TRANSPORT",
            "eventDateTime": "2027-01-04T08:00:00Z",
            "eventClassifierCode": "EST",
            "transportEventTypeCode": "ARRI",
            "eventLocation": {"locationName": "Rotterdam", "UNLocationCode": "NLRTM"},
            "transportCall": {"exportVoyageNumber": "648W", "vessel": {"vesselName": "Maersk Horizon"}},
        },
        {
            "eventType": "EQUIPMENT",
            "eventDateTime": "2026-12-13T10:00:00Z",
            "eventClassifierCode": "ACT",
            "equipmentEventTypeCode": "GTIN",
            "emptyIndicatorCode": "LADEN",
            "eventLocation": {"locationName": "Nhava Sheva", "UNLocationCode": "INNSA"},
        },
        {
            "eventType": "EQUIPMENT",
            "eventDateTime": "2026-12-15T06:00:00Z",
            "eventClassifierCode": "ACT",
            "equipmentEventTypeCode": "LOAD",
            "emptyIndicatorCode": "LADEN",
            "eventLocation": {"locationName": "Nhava Sheva", "UNLocationCode": "INNSA"},
            "transportCall": {"exportVoyageNumber": "648W", "vessel": {"vesselName": "Maersk Horizon"}},
        },
    ]
    milestones = normalize_dcsa_events(payload)
    assert [m.event_code for m in milestones] == ["GTIN", "LOAD", "ARRI"]

    summary = summarize_dcsa_tracking("MSKU9070323", "MAERSK", "Maersk API", payload)
    assert summary.status == "Loaded on Vessel"
    assert summary.classifier == "Actual"
    assert summary.un_locode == "INNSA"
    assert summary.vessel_voyage == "Maersk Horizon / 648W"
    assert "Vessel Arrived: 2027-01-04T08:00:00Z (NLRTM)" in summary.eta_etd
    assert summary.milestones_count == 3


def test_oauth_dcsa_provider_and_cache(tmp_path: Path) -> None:
    calls = {"token": 0, "events": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/token":
            calls["token"] += 1
            assert request.headers.get("Consumer-Key") == "ck-123"
            return httpx.Response(200, json={"access_token": "tok-abc", "expires_in": 3600})
        if request.url.path == "/events":
            calls["events"] += 1
            assert request.headers.get("Authorization") == "Bearer tok-abc"
            assert request.headers.get("Consumer-Key") == "ck-123"
            assert request.url.params.get("equipmentReference") == "MSKU9070323"
            return httpx.Response(
                200,
                json={
                    "events": [
                        {
                            "eventType": "TRANSPORT",
                            "eventDateTime": "2026-12-16T05:00:00Z",
                            "eventClassifierCode": "ACT",
                            "transportEventTypeCode": "DEPA",
                            "eventLocation": {"locationName": "Mundra", "UNLocationCode": "INMUN"},
                            "transportCall": {"exportVoyageNumber": "101W", "vessel": {"vesselName": "Maersk Star"}},
                        }
                    ]
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    cache = TrackingCache(tmp_path / "cache.sqlite3")
    maersk = OAuthDcsaProvider(
        name="Maersk Track & Trace API",
        carrier_code="MAERSK",
        client_id="ck-123",
        client_secret="sec-456",
        token_url="https://api.maersk.test/oauth/token",
        events_url="https://api.maersk.test/events",
        cache=cache,
        extra_headers={"Consumer-Key": "ck-123"},
        send_consumer_key_on_token=True,
        http_client=client,
    )
    svc = ContainerTrackingService(providers={"MAERSK": maersk}, cache=cache, cache_ttl_hours=6.0)

    res1, iso1, _ = svc.track_one("MSKU9070323")
    assert iso1 is True
    assert res1.status == "Vessel Departed"
    assert res1.un_locode == "INMUN"
    assert calls == {"token": 1, "events": 1}

    # Second lookup hits SQLite tracking cache and does not re-call carrier API
    res2, _, _ = svc.track_one("MSKU9070323")
    assert res2.cached is True
    assert "(Cached)" in res2.query_source
    assert calls == {"token": 1, "events": 1}


def test_hapag_apikey_and_terminal49_fallback() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "hlag.test" in str(request.url):
            assert request.headers.get("X-IBM-Client-ID") == "hid"
            assert request.headers.get("X-IBM-Client-Secret") == "hsec"
            return httpx.Response(
                200,
                json=[
                    {
                        "eventType": "EQUIPMENT",
                        "eventDateTime": "2026-12-16T12:00:00Z",
                        "eventClassifierCode": "ACT",
                        "equipmentEventTypeCode": "GTIN",
                        "emptyIndicatorCode": "LADEN",
                        "eventLocation": {"locationName": "Chennai", "UNLocationCode": "INMAA"},
                    }
                ],
            )
        if "terminal49.test" in str(request.url):
            assert request.headers.get("Authorization") == "Token t49key"
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "cnt-1",
                            "type": "container",
                            "attributes": {"pod_discharged_at": "2026-12-16T20:00:00Z"},
                            "relationships": {"shipment": {"data": {"type": "shipment", "id": "shp-1"}}},
                        }
                    ],
                    "included": [
                        {
                            "id": "shp-1",
                            "type": "shipment",
                            "attributes": {
                                "port_of_lading_name": "Nhava Sheva",
                                "port_of_discharge_name": "Hamburg",
                                "pod_vessel_name": "Ever Fortune",
                                "pod_voyage_number": "009E",
                                "pod_eta_at": "2026-12-18T10:00:00Z",
                            },
                        }
                    ],
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    hapag = ApiKeyDcsaProvider(
        name="Hapag-Lloyd Track & Trace API",
        carrier_code="HAPAG_LLOYD",
        events_url="https://api.hlag.test/events",
        auth_headers={"X-IBM-Client-ID": "hid", "X-IBM-Client-Secret": "hsec"},
        http_client=client,
    )
    t49 = Terminal49Provider(api_key="t49key", base_url="https://api.terminal49.test/v2", http_client=client)
    svc = ContainerTrackingService(providers={"HAPAG_LLOYD": hapag}, terminal49=t49)

    r_hl, _, _ = svc.track_one("HLXU1234561")
    assert r_hl.status == "Laden Gate-In (Export)"
    assert r_hl.query_source == "Hapag-Lloyd Track & Trace API"

    # Leased/unconfigured carrier falls back to Terminal49
    r_cosco, _, _ = svc.track_one("CSNU6543216", explicit_carrier="COSCO")
    assert r_cosco.query_source == "Terminal49 API"
    assert r_cosco.status == "Discharged at POD"
    assert r_cosco.vessel_voyage == "Ever Fortune / 009E"

    # When neither carrier API nor Terminal49 is configured, returns clickable portal fallback
    svc_free = ContainerTrackingService(providers={})
    r_free, iso_ok, _ = svc_free.track_one("MSKU9070323")
    assert iso_ok is True
    assert "maersk.com/tracking/MSKU9070323" in r_free.tracking_url
    assert "API Not Configured" in r_free.status


def test_excel_batch_roundtrip_and_cli_demo(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    inp = tmp_path / "exports.xlsx"
    out = tmp_path / "exports_status.xlsx"

    rc1 = cli_main(["init-template", str(inp)])
    assert rc1 == 0
    assert inp.exists()

    rows = read_input_excel(inp)
    assert len(rows) == 5

    rc2 = cli_main(["batch", str(inp), "-o", str(out), "--demo", "--no-cache"])
    assert rc2 == 0
    assert out.exists()

    wb = load_workbook(out)
    assert wb.sheetnames == ["Container Status", "Milestone History"]
    ws_sum = wb["Container Status"]
    assert ws_sum.max_row == 6  # 1 header + 5 sample rows
    # Row 5 in input (MSCU1234567 with blank BL) is invalid ISO 6346
    assert ws_sum.cell(row=5, column=3).value == "NO"
    assert ws_sum.cell(row=5, column=7).value == "Invalid Container Number"
    # Row 2 (MSKU9070323) should be valid and have a clickable tracking URL
    assert ws_sum.cell(row=2, column=3).value == "YES"
    assert "maersk.com" in str(ws_sum.cell(row=2, column=16).value)

    ws_hist = wb["Milestone History"]
    assert ws_hist.max_row > 5

    # Also test single-container CLI check
    rc3 = cli_main(["check", "MSKU9070323", "--demo", "--no-cache"])
    assert rc3 == 0
    captured = capsys.readouterr().out
    assert "MSKU9070323" in captured
    assert "ISO 6346 valid: True" in captured

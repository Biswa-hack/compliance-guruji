"""DCSA Track & Trace v2.2/v3.0 event normalizer and export status summarizer."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

_EQUIPMENT_LABELS: dict[str, str] = {
    "LOAD": "Loaded on Vessel",
    "DISC": "Discharged from Vessel",
    "GTIN": "Gate-In at Terminal",
    "GTOT": "Gate-Out from Terminal",
    "STUF": "Container Stuffed",
    "STRP": "Container Stripped",
    "PICK": "Empty Picked Up",
    "DROP": "Container Dropped Off",
    "INSP": "Container Inspected",
    "RSEA": "Seal Affixed",
    "RMVD": "Seal Removed",
    "AVDO": "Available for Drop-Off",
    "AVPU": "Available for Pick-Up",
    "CUSI": "Customs Inspection",
    "CUSS": "Customs Scanned",
    "CUSR": "Customs Released",
}

_TRANSPORT_LABELS: dict[str, str] = {
    "ARRI": "Vessel Arrived",
    "DEPA": "Vessel Departed",
}

_SHIPMENT_LABELS: dict[str, str] = {
    "RECE": "Shipping Instructions Received",
    "DRFT": "Draft B/L Created",
    "PENA": "Pending Approval",
    "PENU": "Pending Update",
    "REJE": "Rejected",
    "APPR": "Approved",
    "ISSU": "Document Issued",
    "SURR": "B/L Surrendered",
    "SUBM": "Submitted",
    "VOID": "Voided",
    "CONF": "Booking Confirmed",
    "RELS": "Cargo Released",
}

_CLASSIFIER_LABELS: dict[str, str] = {
    "ACT": "Actual",
    "EST": "Estimated",
    "PLN": "Planned",
}


@dataclass
class NormalizedMilestone:
    event_time: str
    event_dt: datetime | None
    event_type: str
    event_code: str
    classifier: str
    status_label: str
    location_name: str
    un_locode: str
    facility_code: str
    vessel_name: str
    voyage_number: str
    empty_indicator: str
    raw_description: str = ""


@dataclass
class TrackingResult:
    container_no: str
    carrier: str
    query_source: str
    status: str
    classifier: str = ""
    event_time: str = ""
    location: str = ""
    un_locode: str = ""
    vessel_voyage: str = ""
    eta_etd: str = ""
    milestones_count: int = 0
    tracking_url: str = ""
    error: str = ""
    milestones: list[NormalizedMilestone] = field(default_factory=list)
    cached: bool = False


def parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _extract_location(ev: dict[str, Any]) -> tuple[str, str, str]:
    """Extract (location_name, un_locode, facility_code) from DCSA event structures."""
    loc = ev.get("eventLocation") or {}
    tcall = ev.get("transportCall") or {}
    tc_loc = tcall.get("location") or {}

    un_locode = (
        loc.get("UNLocationCode")
        or tc_loc.get("UNLocationCode")
        or tcall.get("UNLocationCode")
        or ""
    )
    facility_code = (
        loc.get("facilityCode")
        or tc_loc.get("facilityCode")
        or tcall.get("facilityCode")
        or ""
    )
    name_parts = [
        loc.get("locationName") or tc_loc.get("locationName") or "",
        loc.get("address", {}).get("city") if isinstance(loc.get("address"), dict) else "",
        loc.get("address", {}).get("country") if isinstance(loc.get("address"), dict) else "",
    ]
    location_name = ", ".join(p for p in name_parts if p).strip(", ")
    if not location_name and un_locode:
        location_name = un_locode
    return location_name, str(un_locode), str(facility_code)


def _extract_vessel_voyage(ev: dict[str, Any]) -> tuple[str, str]:
    tcall = ev.get("transportCall") or {}
    vessel = tcall.get("vessel") or {}
    vessel_name = str(vessel.get("vesselName") or vessel.get("name") or "")
    voyage = str(
        tcall.get("exportVoyageNumber")
        or tcall.get("carrierVoyageNumber")
        or tcall.get("importVoyageNumber")
        or ""
    )
    return vessel_name, voyage


def _build_status_label(event_type: str, event_code: str, empty_indicator: str) -> str:
    if event_type == "EQUIPMENT":
        base = _EQUIPMENT_LABELS.get(event_code, f"Equipment {event_code or 'Event'}")
        if event_code == "GTIN" and empty_indicator == "EMPTY":
            return "Empty Gate-In"
        if event_code == "GTIN" and empty_indicator == "LADEN":
            return "Laden Gate-In (Export)"
        if event_code == "GTOT" and empty_indicator == "EMPTY":
            return "Empty Gate-Out (Picked Up)"
        if event_code == "GTOT" and empty_indicator == "LADEN":
            return "Laden Gate-Out"
        return base
    if event_type == "TRANSPORT":
        return _TRANSPORT_LABELS.get(event_code, f"Transport {event_code or 'Event'}")
    if event_type == "SHIPMENT":
        return _SHIPMENT_LABELS.get(event_code, f"Shipment {event_code or 'Event'}")
    return f"{event_type or 'Event'} {event_code}".strip()


def normalize_dcsa_events(payload: Any) -> list[NormalizedMilestone]:
    """Parse a DCSA Track & Trace response payload into sorted NormalizedMilestone items."""
    if isinstance(payload, dict):
        raw_events = payload.get("events") or payload.get("data") or []
    elif isinstance(payload, list):
        raw_events = payload
    else:
        raw_events = []

    milestones: list[NormalizedMilestone] = []
    for ev in raw_events:
        if not isinstance(ev, dict):
            continue
        event_type = str(ev.get("eventType") or "").upper()
        classifier = str(ev.get("eventClassifierCode") or "").upper()
        event_time = str(ev.get("eventDateTime") or ev.get("eventCreatedDateTime") or "")
        event_dt = parse_iso_datetime(event_time)

        if event_type == "EQUIPMENT":
            event_code = str(ev.get("equipmentEventTypeCode") or "").upper()
        elif event_type == "TRANSPORT":
            event_code = str(ev.get("transportEventTypeCode") or "").upper()
        elif event_type == "SHIPMENT":
            event_code = str(ev.get("shipmentEventTypeCode") or "").upper()
        else:
            event_code = str(
                ev.get("equipmentEventTypeCode")
                or ev.get("transportEventTypeCode")
                or ev.get("shipmentEventTypeCode")
                or ""
            ).upper()

        empty_indicator = str(ev.get("emptyIndicatorCode") or "").upper()
        location_name, un_locode, facility_code = _extract_location(ev)
        vessel_name, voyage = _extract_vessel_voyage(ev)
        status_label = _build_status_label(event_type, event_code, empty_indicator)
        raw_desc = str(ev.get("description") or ev.get("reason") or "")

        milestones.append(
            NormalizedMilestone(
                event_time=event_time,
                event_dt=event_dt,
                event_type=event_type,
                event_code=event_code,
                classifier=classifier,
                status_label=status_label,
                location_name=location_name,
                un_locode=un_locode,
                facility_code=facility_code,
                vessel_name=vessel_name,
                voyage_number=voyage,
                empty_indicator=empty_indicator,
                raw_description=raw_desc,
            )
        )

    # Sort chronologically ascending (unknown timestamps go first so latest valid stays at end)
    milestones.sort(key=lambda m: m.event_dt or datetime.min.replace(tzinfo=timezone.utc))
    return milestones


def summarize_dcsa_tracking(
    container_no: str,
    carrier: str,
    query_source: str,
    payload: Any,
    tracking_url: str = "",
) -> TrackingResult:
    """Summarize DCSA milestones into the current export container status."""
    milestones = normalize_dcsa_events(payload)
    if not milestones:
        return TrackingResult(
            container_no=container_no,
            carrier=carrier,
            query_source=query_source,
            status="No Tracking Events Found",
            tracking_url=tracking_url,
            milestones=[],
        )

    actuals = [m for m in milestones if m.classifier == "ACT"]
    # Prefer the latest ACTUAL milestone; fallback to latest milestone if only EST/PLN exist
    current = actuals[-1] if actuals else milestones[-1]

    # Look for future/estimated arrival or departure for ETA/ETD context
    eta_candidates = [
        m for m in milestones
        if m.classifier in ("EST", "PLN") and m.event_code in ("ARRI", "DEPA", "DISC")
    ]
    eta_str = ""
    if eta_candidates:
        next_ev = eta_candidates[-1]
        loc = next_ev.un_locode or next_ev.location_name
        eta_str = f"{next_ev.status_label}: {next_ev.event_time}" + (f" ({loc})" if loc else "")

    vessel_voyage = ""
    if current.vessel_name:
        vessel_voyage = current.vessel_name + (f" / {current.voyage_number}" if current.voyage_number else "")
    else:
        # Fallback to the most recent milestone that carries vessel info
        for m in reversed(milestones):
            if m.vessel_name:
                vessel_voyage = m.vessel_name + (f" / {m.voyage_number}" if m.voyage_number else "")
                break

    loc_display = current.location_name
    if current.facility_code and current.facility_code not in loc_display:
        loc_display = f"{loc_display} ({current.facility_code})" if loc_display else current.facility_code

    return TrackingResult(
        container_no=container_no,
        carrier=carrier,
        query_source=query_source,
        status=current.status_label,
        classifier=_CLASSIFIER_LABELS.get(current.classifier, current.classifier),
        event_time=current.event_time,
        location=loc_display,
        un_locode=current.un_locode,
        vessel_voyage=vessel_voyage,
        eta_etd=eta_str,
        milestones_count=len(milestones),
        tracking_url=tracking_url,
        milestones=milestones,
    )

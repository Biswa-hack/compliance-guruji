"""High-level container tracking orchestrator with validation, routing, and caching."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from .cache import TrackingCache
from .dcsa import NormalizedMilestone, TrackingResult, parse_iso_datetime
from .iso6346 import (
    CARRIER_REGISTRY,
    detect_carrier,
    get_carrier_tracking_url,
    validate_container_number,
)
from .providers import (
    DemoDcsaProvider,
    ProviderError,
    Terminal49Provider,
    TrackingProvider,
)


def _serialize_result(result: TrackingResult) -> dict[str, Any]:
    data = asdict(result)
    for m in data.get("milestones", []):
        m.pop("event_dt", None)
    return data


def _deserialize_result(data: dict[str, Any], cached: bool = True) -> TrackingResult:
    milestones = [
        NormalizedMilestone(
            event_time=m.get("event_time", ""),
            event_dt=parse_iso_datetime(m.get("event_time", "")),
            event_type=m.get("event_type", ""),
            event_code=m.get("event_code", ""),
            classifier=m.get("classifier", ""),
            status_label=m.get("status_label", ""),
            location_name=m.get("location_name", ""),
            un_locode=m.get("un_locode", ""),
            facility_code=m.get("facility_code", ""),
            vessel_name=m.get("vessel_name", ""),
            voyage_number=m.get("voyage_number", ""),
            empty_indicator=m.get("empty_indicator", ""),
            raw_description=m.get("raw_description", ""),
        )
        for m in data.get("milestones", [])
    ]
    return TrackingResult(
        container_no=data.get("container_no", ""),
        carrier=data.get("carrier", ""),
        query_source=data.get("query_source", ""),
        status=data.get("status", ""),
        classifier=data.get("classifier", ""),
        event_time=data.get("event_time", ""),
        location=data.get("location", ""),
        un_locode=data.get("un_locode", ""),
        vessel_voyage=data.get("vessel_voyage", ""),
        eta_etd=data.get("eta_etd", ""),
        milestones_count=int(data.get("milestones_count", len(milestones))),
        tracking_url=data.get("tracking_url", ""),
        error=data.get("error", ""),
        milestones=milestones,
        cached=cached,
    )


class ContainerTrackingService:
    """Coordinates ISO 6346 checks, carrier selection, SQLite cache, and API fallbacks."""

    def __init__(
        self,
        *,
        providers: dict[str, TrackingProvider],
        terminal49: Terminal49Provider | None = None,
        cache: TrackingCache | None = None,
        cache_ttl_hours: float = 6.0,
        demo: bool = False,
    ) -> None:
        self.providers = providers
        self.terminal49 = terminal49
        self.cache = cache
        self.cache_ttl_hours = cache_ttl_hours
        self.demo = demo
        self._demo_provider = DemoDcsaProvider()

    def track_one(
        self,
        container_no: str,
        explicit_carrier: str = "",
        booking_bl: str = "",
    ) -> tuple[TrackingResult, bool, str]:
        """Track a single container. Returns (TrackingResult, iso_valid, detection_note)."""
        validation = validate_container_number(container_no)
        norm_no = validation.normalized or (container_no or "").strip().upper()
        carrier_code, detection_note = detect_carrier(norm_no, explicit_carrier)
        tracking_url = get_carrier_tracking_url(carrier_code, norm_no or booking_bl)

        if not validation.is_valid and not booking_bl:
            return (
                TrackingResult(
                    container_no=norm_no,
                    carrier=carrier_code,
                    query_source="ISO-6346 Validator",
                    status="Invalid Container Number",
                    tracking_url=tracking_url,
                    error=validation.reason,
                ),
                False,
                detection_note,
            )

        if self.demo:
            demo_res = self._demo_provider.fetch_container(norm_no, carrier_code, booking_bl)
            return demo_res, validation.is_valid, detection_note

        cache_key = f"{carrier_code}:{norm_no}:{booking_bl.strip().upper()}"
        if self.cache and self.cache_ttl_hours > 0:
            cached = self.cache.get_tracking(cache_key, self.cache_ttl_hours)
            if cached:
                _, payload = cached
                res = _deserialize_result(payload, cached=True)
                res.query_source = f"{res.query_source} (Cached)"
                return res, validation.is_valid, detection_note

        provider = self.providers.get(carrier_code)
        result: TrackingResult | None = None

        if provider and provider.is_configured():
            try:
                result = provider.fetch_container(norm_no, carrier_code, booking_bl)
            except ProviderError as exc:
                result = TrackingResult(
                    container_no=norm_no,
                    carrier=carrier_code,
                    query_source=provider.name,
                    status="API Lookup Failed",
                    tracking_url=tracking_url,
                    error=str(exc),
                )
        elif self.terminal49 and self.terminal49.is_configured():
            try:
                result = self.terminal49.fetch_container(norm_no, carrier_code, booking_bl)
            except ProviderError as exc:
                result = TrackingResult(
                    container_no=norm_no,
                    carrier=carrier_code,
                    query_source=self.terminal49.name,
                    status="Aggregator Lookup Failed",
                    tracking_url=tracking_url,
                    error=str(exc),
                )
        else:
            portal = CARRIER_REGISTRY.get(carrier_code, {}).get("portal_url", "")
            hint = (
                f"Configure {carrier_code} free developer API in .env (portal: {portal}) or set TERMINAL49_API_KEY."
                if portal
                else "Specify Carrier column or set TERMINAL49_API_KEY in .env."
            )
            result = TrackingResult(
                container_no=norm_no,
                carrier=carrier_code,
                query_source="Portal Link Only (No API Key)",
                status="API Not Configured — Use Portal Link",
                tracking_url=tracking_url,
                error=hint,
            )

        # Cache successful lookups (do not cache hard API errors or unconfigured responses)
        if self.cache and self.cache_ttl_hours > 0 and result and not result.error and result.milestones_count > 0:
            self.cache.set_tracking(cache_key, carrier_code, result.query_source, _serialize_result(result))

        return result, validation.is_valid, detection_note

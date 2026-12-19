"""Pluggable Carrier Developer API (DCSA) + Terminal49 fallback + Demo providers."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from .cache import TrackingCache
from .dcsa import NormalizedMilestone, TrackingResult, parse_iso_datetime, summarize_dcsa_tracking
from .iso6346 import CARRIER_REGISTRY, get_carrier_scac, get_carrier_tracking_url


class ProviderError(RuntimeError):
    """Raised when an upstream API request fails with an actionable message."""


class TrackingProvider(Protocol):
    name: str

    def is_configured(self) -> bool: ...

    def fetch_container(
        self,
        container_no: str,
        carrier_code: str,
        booking_bl: str = "",
    ) -> TrackingResult: ...


@dataclass
class HttpSettings:
    timeout_seconds: float = 20.0
    max_retries: int = 2


def _request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
    data: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    max_retries: int = 2,
) -> httpx.Response:
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            resp = client.request(
                method,
                url,
                headers=headers,
                params=params,
                data=data,
                json=json_body,
            )
            if resp.status_code in (429, 502, 503, 504) and attempt < max_retries:
                retry_after = resp.headers.get("Retry-After")
                delay = float(retry_after) if retry_after and retry_after.isdigit() else float(2**attempt)
                time.sleep(min(delay, 5.0))
                continue
            return resp
        except httpx.RequestError as exc:
            last_exc = exc
            if attempt < max_retries:
                time.sleep(float(2**attempt))
                continue
            raise ProviderError(f"Network error contacting {url}: {exc}") from exc
    raise ProviderError(f"Request failed for {url}: {last_exc}")


class OAuthDcsaProvider:
    """Base adapter for DCSA Track & Trace APIs using OAuth2 client_credentials (Maersk, CMA CGM, MSC, ONE)."""

    def __init__(
        self,
        *,
        name: str,
        carrier_code: str,
        client_id: str,
        client_secret: str,
        token_url: str,
        events_url: str,
        cache: TrackingCache | None = None,
        extra_headers: dict[str, str] | None = None,
        send_consumer_key_on_token: bool = False,
        equipment_param: str = "equipmentReference",
        scope: str = "",
        http_client: httpx.Client | None = None,
        settings: HttpSettings | None = None,
    ) -> None:
        self.name = name
        self.carrier_code = carrier_code
        self.client_id = client_id.strip()
        self.client_secret = client_secret.strip()
        self.token_url = token_url.strip()
        self.events_url = events_url.strip()
        self.cache = cache
        self.extra_headers = extra_headers or {}
        self.send_consumer_key_on_token = send_consumer_key_on_token
        self.equipment_param = equipment_param
        self.scope = scope.strip()
        self.settings = settings or HttpSettings()
        self._client = http_client

    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret and self.token_url and self.events_url)

    def _get_client(self) -> tuple[httpx.Client, bool]:
        if self._client is not None:
            return self._client, False
        return httpx.Client(timeout=self.settings.timeout_seconds), True

    def _fetch_token(self, client: httpx.Client) -> str:
        if self.cache:
            cached = self.cache.get_token(self.name)
            if cached:
                return cached

        headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
        if self.send_consumer_key_on_token:
            headers["Consumer-Key"] = self.client_id

        form_data = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }
        if self.scope:
            form_data["scope"] = self.scope

        resp = _request_with_retry(
            client,
            "POST",
            self.token_url,
            headers=headers,
            data=form_data,
            max_retries=self.settings.max_retries,
        )
        if resp.status_code >= 400:
            raise ProviderError(f"{self.name} OAuth2 failed ({resp.status_code}): {resp.text[:250]}")

        body = resp.json()
        token = body.get("access_token")
        if not token:
            raise ProviderError(f"{self.name} OAuth2 response missing access_token")
        expires_in = int(body.get("expires_in") or 3600)
        if self.cache:
            self.cache.set_token(self.name, token, expires_in)
        return str(token)

    def fetch_container(
        self,
        container_no: str,
        carrier_code: str,
        booking_bl: str = "",
    ) -> TrackingResult:
        if not self.is_configured():
            raise ProviderError(f"{self.name} credentials not configured.")

        client, should_close = self._get_client()
        try:
            token = self._fetch_token(client)
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                **self.extra_headers,
            }
            params: dict[str, str] = {}
            if container_no:
                params[self.equipment_param] = container_no
            elif booking_bl:
                params["transportDocumentReference"] = booking_bl

            resp = _request_with_retry(
                client,
                "GET",
                self.events_url,
                headers=headers,
                params=params,
                max_retries=self.settings.max_retries,
            )
            if resp.status_code == 404 and booking_bl and container_no:
                # Retry using Bill of Lading / Transport Document Reference
                resp = _request_with_retry(
                    client,
                    "GET",
                    self.events_url,
                    headers=headers,
                    params={"transportDocumentReference": booking_bl},
                    max_retries=self.settings.max_retries,
                )

            if resp.status_code == 404:
                return TrackingResult(
                    container_no=container_no,
                    carrier=carrier_code,
                    query_source=self.name,
                    status="Not Found / Not Mapped to Account",
                    tracking_url=get_carrier_tracking_url(carrier_code, container_no or booking_bl),
                    error="404 from carrier API (check Customer Code mapping or container number)",
                )
            if resp.status_code >= 400:
                raise ProviderError(f"{self.name} API error ({resp.status_code}): {resp.text[:250]}")

            payload = resp.json()
            return summarize_dcsa_tracking(
                container_no=container_no,
                carrier=carrier_code,
                query_source=self.name,
                payload=payload,
                tracking_url=get_carrier_tracking_url(carrier_code, container_no or booking_bl),
            )
        finally:
            if should_close:
                client.close()


class ApiKeyDcsaProvider:
    """Adapter for DCSA APIs using static header credentials (e.g., Hapag-Lloyd X-IBM-Client-ID/Secret)."""

    def __init__(
        self,
        *,
        name: str,
        carrier_code: str,
        events_url: str,
        auth_headers: dict[str, str],
        equipment_param: str = "equipmentReference",
        http_client: httpx.Client | None = None,
        settings: HttpSettings | None = None,
    ) -> None:
        self.name = name
        self.carrier_code = carrier_code
        self.events_url = events_url.strip()
        self.auth_headers = {k: v.strip() for k, v in auth_headers.items()}
        self.equipment_param = equipment_param
        self.settings = settings or HttpSettings()
        self._client = http_client

    def is_configured(self) -> bool:
        return bool(self.events_url) and all(bool(v) for v in self.auth_headers.values())

    def fetch_container(
        self,
        container_no: str,
        carrier_code: str,
        booking_bl: str = "",
    ) -> TrackingResult:
        if not self.is_configured():
            raise ProviderError(f"{self.name} credentials not configured.")

        client = self._client or httpx.Client(timeout=self.settings.timeout_seconds)
        should_close = self._client is None
        try:
            headers = {"Accept": "application/json", **self.auth_headers}
            params: dict[str, str] = {}
            if container_no:
                params[self.equipment_param] = container_no
            elif booking_bl:
                params["transportDocumentReference"] = booking_bl

            resp = _request_with_retry(
                client,
                "GET",
                self.events_url,
                headers=headers,
                params=params,
                max_retries=self.settings.max_retries,
            )
            if resp.status_code == 404:
                return TrackingResult(
                    container_no=container_no,
                    carrier=carrier_code,
                    query_source=self.name,
                    status="Not Found in Carrier API",
                    tracking_url=get_carrier_tracking_url(carrier_code, container_no or booking_bl),
                    error="404 Not Found",
                )
            if resp.status_code >= 400:
                raise ProviderError(f"{self.name} API error ({resp.status_code}): {resp.text[:250]}")

            payload = resp.json()
            return summarize_dcsa_tracking(
                container_no=container_no,
                carrier=carrier_code,
                query_source=self.name,
                payload=payload,
                tracking_url=get_carrier_tracking_url(carrier_code, container_no or booking_bl),
            )
        finally:
            if should_close:
                client.close()


class Terminal49Provider:
    """Optional multi-carrier fallback using Terminal49 v2 API (Free tier: 10 active containers, PAYG from ~$10/mo)."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.terminal49.com/v2",
        auto_create_request: bool = True,
        http_client: httpx.Client | None = None,
        settings: HttpSettings | None = None,
    ) -> None:
        self.name = "Terminal49 API"
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.auto_create_request = auto_create_request
        self.settings = settings or HttpSettings()
        self._client = http_client

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Token {self.api_key}",
            "Content-Type": "application/vnd.api+json",
            "Accept": "application/vnd.api+json",
        }

    def fetch_container(
        self,
        container_no: str,
        carrier_code: str,
        booking_bl: str = "",
    ) -> TrackingResult:
        if not self.is_configured():
            raise ProviderError("TERMINAL49_API_KEY is not configured.")

        client = self._client or httpx.Client(timeout=self.settings.timeout_seconds)
        should_close = self._client is None
        try:
            resp = _request_with_retry(
                client,
                "GET",
                f"{self.base_url}/containers",
                headers=self._headers(),
                params={"filter[number]": container_no, "include": "shipment"},
                max_retries=self.settings.max_retries,
            )
            if resp.status_code >= 400:
                raise ProviderError(f"Terminal49 error ({resp.status_code}): {resp.text[:250]}")

            data = resp.json()
            items = data.get("data") or []
            if not items and self.auto_create_request and (booking_bl or container_no):
                scac = get_carrier_scac(carrier_code)
                req_type = "bill_of_lading" if booking_bl else "container"
                req_num = booking_bl or container_no
                if scac:
                    create_resp = _request_with_retry(
                        client,
                        "POST",
                        f"{self.base_url}/tracking_requests",
                        headers=self._headers(),
                        json_body={
                            "data": {
                                "type": "tracking_request",
                                "attributes": {
                                    "request_type": req_type,
                                    "request_number": req_num,
                                    "scac": scac,
                                },
                            }
                        },
                        max_retries=self.settings.max_retries,
                    )
                    if create_resp.status_code in (200, 201, 202):
                        return TrackingResult(
                            container_no=container_no,
                            carrier=carrier_code,
                            query_source=self.name,
                            status="Tracking Requested (Pending Carrier Sync)",
                            tracking_url=get_carrier_tracking_url(carrier_code, container_no or booking_bl),
                        )
                return TrackingResult(
                    container_no=container_no,
                    carrier=carrier_code,
                    query_source=self.name,
                    status="Not Found in Terminal49",
                    tracking_url=get_carrier_tracking_url(carrier_code, container_no or booking_bl),
                    error="No matching container; specify Carrier + B/L to create tracking request",
                )

            return self._parse_terminal49_response(container_no, carrier_code, data, booking_bl)
        finally:
            if should_close:
                client.close()

    def _parse_terminal49_response(
        self,
        container_no: str,
        carrier_code: str,
        payload: dict[str, Any],
        booking_bl: str,
    ) -> TrackingResult:
        items = payload.get("data") or []
        if not items:
            return TrackingResult(
                container_no=container_no,
                carrier=carrier_code,
                query_source=self.name,
                status="Not Found in Terminal49",
                tracking_url=get_carrier_tracking_url(carrier_code, container_no or booking_bl),
            )

        container = items[0]
        attrs = container.get("attributes") or {}
        included = {
            (inc.get("type"), inc.get("id")): inc.get("attributes") or {}
            for inc in (payload.get("included") or [])
        }
        ship_rel = ((container.get("relationships") or {}).get("shipment") or {}).get("data") or {}
        ship_attrs = included.get((ship_rel.get("type"), ship_rel.get("id")), {})

        # Map Terminal49 milestone fields into unified timeline
        milestone_specs = [
            ("Empty Out", attrs.get("empty_terminated_at"), "GTOT", "ACT"),
            ("POL Departed", ship_attrs.get("pol_atd_at"), "DEPA", "ACT"),
            ("POD Arrived", ship_attrs.get("pod_ata_at"), "ARRI", "ACT"),
            ("Discharged at POD", attrs.get("pod_discharged_at"), "DISC", "ACT"),
            ("Available for Pick-Up", "Yes" if attrs.get("available_for_pickup") else None, "AVPU", "ACT"),
            ("Full Gate-Out (POD)", attrs.get("pod_full_out_at"), "GTOT", "ACT"),
        ]
        milestones: list[NormalizedMilestone] = []
        vessel = str(ship_attrs.get("pod_vessel_name") or ship_attrs.get("pol_vessel_name") or "")
        voyage = str(ship_attrs.get("pod_voyage_number") or ship_attrs.get("pol_voyage_number") or "")
        pol = str(ship_attrs.get("port_of_lading_name") or "")
        pod = str(ship_attrs.get("port_of_discharge_name") or "")

        for label, ts, code, clf in milestone_specs:
            if not ts or ts == "Yes":
                continue
            milestones.append(
                NormalizedMilestone(
                    event_time=str(ts),
                    event_dt=parse_iso_datetime(str(ts)),
                    event_type="EQUIPMENT",
                    event_code=code,
                    classifier=clf,
                    status_label=label,
                    location_name=pod if "POD" in label else pol,
                    un_locode="",
                    facility_code="",
                    vessel_name=vessel,
                    voyage_number=voyage,
                    empty_indicator="",
                )
            )

        milestones.sort(key=lambda m: m.event_dt or parse_iso_datetime("1970-01-01T00:00:00Z"))  # type: ignore[arg-type]
        latest = milestones[-1] if milestones else None
        eta_val = ship_attrs.get("pod_eta_at") or ship_attrs.get("pol_etd_at") or ""

        return TrackingResult(
            container_no=container_no,
            carrier=carrier_code,
            query_source=self.name,
            status=latest.status_label if latest else ("In Transit" if ship_attrs else "Tracked (No Milestones Yet)"),
            classifier="Actual" if latest else "Estimated",
            event_time=latest.event_time if latest else "",
            location=latest.location_name if latest else (pod or pol),
            vessel_voyage=f"{vessel} / {voyage}".strip(" /"),
            eta_etd=f"ETA: {eta_val}" if eta_val else "",
            milestones_count=len(milestones),
            tracking_url=get_carrier_tracking_url(carrier_code, container_no or booking_bl),
            milestones=milestones,
        )


class DemoDcsaProvider:
    """Offline realistic DCSA v2.2 simulator for verifying the pipeline before adding API keys."""

    name = "Demo DCSA Simulator"

    def is_configured(self) -> bool:
        return True

    def fetch_container(
        self,
        container_no: str,
        carrier_code: str,
        booking_bl: str = "",
    ) -> TrackingResult:
        carrier_meta = CARRIER_REGISTRY.get(carrier_code, {})
        carrier_name = str(carrier_meta.get("name") or carrier_code)

        # Deterministic realistic export scenarios based on container hash
        bucket = sum(ord(c) for c in (container_no or booking_bl or "DEMO")) % 4
        events_by_bucket: dict[int, list[dict[str, Any]]] = {
            0: [
                {
                    "eventType": "EQUIPMENT",
                    "eventDateTime": "2026-12-12T09:15:00Z",
                    "eventClassifierCode": "ACT",
                    "equipmentEventTypeCode": "GTOT",
                    "emptyIndicatorCode": "EMPTY",
                    "eventLocation": {"locationName": "JNPT Nhava Sheva Empty Yard", "UNLocationCode": "INNSA"},
                },
                {
                    "eventType": "EQUIPMENT",
                    "eventDateTime": "2026-12-13T16:40:00Z",
                    "eventClassifierCode": "ACT",
                    "equipmentEventTypeCode": "GTIN",
                    "emptyIndicatorCode": "LADEN",
                    "eventLocation": {"locationName": "NSICT Terminal, Nhava Sheva", "UNLocationCode": "INNSA"},
                },
                {
                    "eventType": "EQUIPMENT",
                    "eventDateTime": "2026-12-15T06:20:00Z",
                    "eventClassifierCode": "ACT",
                    "equipmentEventTypeCode": "LOAD",
                    "emptyIndicatorCode": "LADEN",
                    "eventLocation": {"locationName": "Nhava Sheva (INNSA)", "UNLocationCode": "INNSA"},
                    "transportCall": {
                        "exportVoyageNumber": "648W",
                        "vessel": {"vesselName": f"{carrier_name} Horizon"},
                    },
                },
                {
                    "eventType": "TRANSPORT",
                    "eventDateTime": "2026-12-15T18:05:00Z",
                    "eventClassifierCode": "ACT",
                    "transportEventTypeCode": "DEPA",
                    "eventLocation": {"locationName": "Nhava Sheva (INNSA)", "UNLocationCode": "INNSA"},
                    "transportCall": {
                        "exportVoyageNumber": "648W",
                        "vessel": {"vesselName": f"{carrier_name} Horizon"},
                    },
                },
                {
                    "eventType": "TRANSPORT",
                    "eventDateTime": "2027-01-04T08:00:00Z",
                    "eventClassifierCode": "EST",
                    "transportEventTypeCode": "ARRI",
                    "eventLocation": {"locationName": "Rotterdam Maasvlakte II", "UNLocationCode": "NLRTM"},
                    "transportCall": {
                        "exportVoyageNumber": "648W",
                        "vessel": {"vesselName": f"{carrier_name} Horizon"},
                    },
                },
            ],
            1: [
                {
                    "eventType": "EQUIPMENT",
                    "eventDateTime": "2026-12-16T11:30:00Z",
                    "eventClassifierCode": "ACT",
                    "equipmentEventTypeCode": "GTIN",
                    "emptyIndicatorCode": "LADEN",
                    "eventLocation": {"locationName": "Mundra Container Terminal (CT4)", "UNLocationCode": "INMUN"},
                },
                {
                    "eventType": "TRANSPORT",
                    "eventDateTime": "2026-12-19T04:00:00Z",
                    "eventClassifierCode": "EST",
                    "transportEventTypeCode": "DEPA",
                    "eventLocation": {"locationName": "Mundra Port", "UNLocationCode": "INMUN"},
                    "transportCall": {
                        "exportVoyageNumber": "412E",
                        "vessel": {"vesselName": f"{carrier_name} Explorer"},
                    },
                },
            ],
            2: [
                {
                    "eventType": "EQUIPMENT",
                    "eventDateTime": "2026-12-01T14:00:00Z",
                    "eventClassifierCode": "ACT",
                    "equipmentEventTypeCode": "LOAD",
                    "emptyIndicatorCode": "LADEN",
                    "eventLocation": {"locationName": "Chennai Port", "UNLocationCode": "INMAA"},
                    "transportCall": {
                        "exportVoyageNumber": "220W",
                        "vessel": {"vesselName": f"{carrier_name} Express"},
                    },
                },
                {
                    "eventType": "EQUIPMENT",
                    "eventDateTime": "2026-12-16T19:45:00Z",
                    "eventClassifierCode": "ACT",
                    "equipmentEventTypeCode": "DISC",
                    "emptyIndicatorCode": "LADEN",
                    "eventLocation": {"locationName": "Jebel Ali T3 (Transshipment)", "UNLocationCode": "AEJEA"},
                    "transportCall": {
                        "exportVoyageNumber": "220W",
                        "vessel": {"vesselName": f"{carrier_name} Express"},
                    },
                },
                {
                    "eventType": "TRANSPORT",
                    "eventDateTime": "2026-12-27T10:30:00Z",
                    "eventClassifierCode": "EST",
                    "transportEventTypeCode": "ARRI",
                    "eventLocation": {"locationName": "Hamburg Eurogate", "UNLocationCode": "DEHAM"},
                },
            ],
            3: [
                {
                    "eventType": "EQUIPMENT",
                    "eventDateTime": "2026-11-28T08:10:00Z",
                    "eventClassifierCode": "ACT",
                    "equipmentEventTypeCode": "LOAD",
                    "emptyIndicatorCode": "LADEN",
                    "eventLocation": {"locationName": "Nhava Sheva (INNSA)", "UNLocationCode": "INNSA"},
                },
                {
                    "eventType": "EQUIPMENT",
                    "eventDateTime": "2026-12-14T15:20:00Z",
                    "eventClassifierCode": "ACT",
                    "equipmentEventTypeCode": "DISC",
                    "emptyIndicatorCode": "LADEN",
                    "eventLocation": {"locationName": "Felixstowe Terminal", "UNLocationCode": "GBFXT"},
                },
                {
                    "eventType": "EQUIPMENT",
                    "eventDateTime": "2026-12-16T10:05:00Z",
                    "eventClassifierCode": "ACT",
                    "equipmentEventTypeCode": "GTOT",
                    "emptyIndicatorCode": "LADEN",
                    "eventLocation": {"locationName": "Felixstowe Gate Out", "UNLocationCode": "GBFXT"},
                },
            ],
        }
        return summarize_dcsa_tracking(
            container_no=container_no,
            carrier=carrier_code,
            query_source=self.name,
            payload=events_by_bucket[bucket],
            tracking_url=get_carrier_tracking_url(carrier_code, container_no or booking_bl),
        )


def build_providers_from_env(
    cache: TrackingCache | None = None,
    http_client: httpx.Client | None = None,
) -> tuple[dict[str, TrackingProvider], Terminal49Provider | None]:
    """Instantiate configured free carrier developer API adapters & optional Terminal49 fallback."""
    providers: dict[str, TrackingProvider] = {}

    maersk_key = os.getenv("MAERSK_CONSUMER_KEY", "")
    maersk_secret = os.getenv("MAERSK_CLIENT_SECRET", "")
    if maersk_key and maersk_secret:
        providers["MAERSK"] = OAuthDcsaProvider(
            name="Maersk Track & Trace API",
            carrier_code="MAERSK",
            client_id=maersk_key,
            client_secret=maersk_secret,
            token_url=os.getenv(
                "MAERSK_TOKEN_URL",
                "https://api.maersk.com/customer-identity/oauth/v2/access_token",
            ),
            events_url=os.getenv(
                "MAERSK_EVENTS_URL",
                "https://api.maersk.com/track-and-trace-private/events",
            ),
            cache=cache,
            extra_headers={"Consumer-Key": maersk_key},
            send_consumer_key_on_token=True,
            http_client=http_client,
        )

    hapag_id = os.getenv("HAPAG_CLIENT_ID", "")
    hapag_secret = os.getenv("HAPAG_CLIENT_SECRET", "")
    if hapag_id and hapag_secret:
        providers["HAPAG_LLOYD"] = ApiKeyDcsaProvider(
            name="Hapag-Lloyd Track & Trace API",
            carrier_code="HAPAG_LLOYD",
            events_url=os.getenv(
                "HAPAG_EVENTS_URL",
                "https://api.hlag.com/hlag/external/v2/events",
            ),
            auth_headers={
                "X-IBM-Client-ID": hapag_id,
                "X-IBM-Client-Secret": hapag_secret,
            },
            http_client=http_client,
        )

    cma_id = os.getenv("CMA_CLIENT_ID", "")
    cma_secret = os.getenv("CMA_CLIENT_SECRET", "")
    if cma_id and cma_secret:
        providers["CMA_CGM"] = OAuthDcsaProvider(
            name="CMA CGM Track & Trace API",
            carrier_code="CMA_CGM",
            client_id=cma_id,
            client_secret=cma_secret,
            token_url=os.getenv(
                "CMA_TOKEN_URL",
                "https://api-portal.cma-cgm.com/v1/oauth/token",
            ),
            events_url=os.getenv(
                "CMA_EVENTS_URL",
                "https://api-portal.cma-cgm.com/v1/track-and-trace/events",
            ),
            equipment_param=os.getenv("CMA_EQUIPMENT_PARAM", "equipmentReference"),
            cache=cache,
            http_client=http_client,
        )

    # Generic DCSA carrier configurator for MSC, ONE, ZIM, etc.
    for code, label in (("MSC", "MSC Track & Trace API"), ("ONE", "ONE Track & Trace API"), ("ZIM", "ZIM Track & Trace API")):
        cid = os.getenv(f"{code}_CLIENT_ID", "")
        csec = os.getenv(f"{code}_CLIENT_SECRET", "")
        turl = os.getenv(f"{code}_TOKEN_URL", "")
        eurl = os.getenv(f"{code}_EVENTS_URL", "")
        api_key = os.getenv(f"{code}_API_KEY", "")
        api_key_header = os.getenv(f"{code}_API_KEY_HEADER", "X-API-Key")
        if cid and csec and turl and eurl:
            providers[code] = OAuthDcsaProvider(
                name=label,
                carrier_code=code,
                client_id=cid,
                client_secret=csec,
                token_url=turl,
                events_url=eurl,
                cache=cache,
                extra_headers={api_key_header: api_key} if api_key else None,
                http_client=http_client,
            )
        elif api_key and eurl:
            providers[code] = ApiKeyDcsaProvider(
                name=label,
                carrier_code=code,
                events_url=eurl,
                auth_headers={api_key_header: api_key},
                http_client=http_client,
            )

    t49_key = os.getenv("TERMINAL49_API_KEY", "")
    t49 = (
        Terminal49Provider(
            api_key=t49_key,
            base_url=os.getenv("TERMINAL49_BASE_URL", "https://api.terminal49.com/v2"),
            http_client=http_client,
        )
        if t49_key
        else None
    )
    return providers, t49

"""ISO 6346 container number validation, BIC prefix mapping, and carrier portal URLs."""

from __future__ import annotations

import re
from dataclasses import dataclass

# ISO 6346 character-to-numeric mapping (multiples of 11 are skipped: 11, 22, 33)
_ISO_CHAR_VALUES: dict[str, int] = {
    "A": 10, "B": 12, "C": 13, "D": 14, "E": 15, "F": 16, "G": 17, "H": 18, "I": 19,
    "J": 20, "K": 21, "L": 23, "M": 24, "N": 25, "O": 26, "P": 27, "Q": 28, "R": 29,
    "S": 30, "T": 31, "U": 32, "V": 34, "W": 35, "X": 36, "Y": 37, "Z": 38,
}

_CONTAINER_RE = re.compile(r"^([A-Z]{3})([UJZ])(\d{6})(\d)$")

# Canonical carrier metadata: SCAC, display name, BIC owner prefixes, and free public web tracking URL templates.
CARRIER_REGISTRY: dict[str, dict[str, object]] = {
    "MAERSK": {
        "name": "Maersk",
        "scac": "MAEU",
        "prefixes": {"MAEU", "MRKU", "MSKU", "MCAU", "MIEU", "MMAU", "MNBU", "MRSU", "SUDU", "HASU", "SEAU"},
        "tracking_url": "https://www.maersk.com/tracking/{ref}",
        "portal_url": "https://developer.maersk.com",
    },
    "MSC": {
        "name": "MSC (Mediterranean Shipping Company)",
        "scac": "MSCU",
        "prefixes": {"MSCU", "MEDU", "MSBU", "MSDU", "MSGU", "MSMU", "MSNU"},
        "tracking_url": "https://www.msc.com/en/track-a-shipment?agencyPath=msc&trackingNumber={ref}",
        "portal_url": "https://developer.msc.com",
    },
    "CMA_CGM": {
        "name": "CMA CGM",
        "scac": "CMDU",
        "prefixes": {"CMAU", "CGMU", "CGHU", "AMCU", "CMDU", "ECMU", "CGTU", "APZU", "ANLC"},
        "tracking_url": "https://www.cma-cgm.com/ebusiness/tracking/search?SearchBy=Container&Reference={ref}",
        "portal_url": "https://api-portal.cma-cgm.com",
    },
    "HAPAG_LLOYD": {
        "name": "Hapag-Lloyd",
        "scac": "HLCU",
        "prefixes": {"HLXU", "HLBU", "HLCU", "FANU", "HAMU", "UAEU", "CGLU", "DFSU"},
        "tracking_url": "https://www.hapag-lloyd.com/en/online-business/track/track-by-container-solution.html?container={ref}",
        "portal_url": "https://api-portal.hlag.com",
    },
    "ONE": {
        "name": "ONE (Ocean Network Express)",
        "scac": "ONEY",
        "prefixes": {"ONEU", "NYKU", "MOSU", "KKFU", "KKSU", "KOCU"},
        "tracking_url": "https://ecomm.one-line.com/one-ecom/manage-shipment/cargo-tracking?rnum={ref}",
        "portal_url": "https://developer.one-line.com",
    },
    "COSCO": {
        "name": "COSCO Shipping",
        "scac": "COSU",
        "prefixes": {"CSGU", "CSNU", "CBHU", "CCLU", "CSLU", "COSU"},
        "tracking_url": "https://elines.coscoshipping.com/ebusiness/cargoTracking?trackingType=CONTAINER&number={ref}",
        "portal_url": "https://synconhub.coscoshipping.com",
    },
    "EVERGREEN": {
        "name": "Evergreen Line",
        "scac": "EGLV",
        "prefixes": {"EMCU", "EGHU", "EGSU", "EISU", "EITU", "EGLV"},
        "tracking_url": "https://ct.shipmentlink.com/servlet/TDB1_CargoTracking.do",
        "portal_url": "https://www.shipmentlink.com",
    },
    "YANG_MING": {
        "name": "Yang Ming",
        "scac": "YMLU",
        "prefixes": {"YMLU", "YMMU"},
        "tracking_url": "https://www.yangming.com/e-service/Track_Trace/track_trace_cargo_tracking.aspx?rdolType=CT&str={ref}",
        "portal_url": "https://www.yangming.com",
    },
    "ZIM": {
        "name": "ZIM",
        "scac": "ZIMU",
        "prefixes": {"ZIMU", "ZCSU"},
        "tracking_url": "https://www.zim.com/tools/track-a-shipment?consnumber={ref}",
        "portal_url": "https://api.zim.com",
    },
    "HMM": {
        "name": "HMM",
        "scac": "HDMU",
        "prefixes": {"HDMU", "HMMU"},
        "tracking_url": "https://www.hmm21.com/cms/business/ebiz/trackTrace/trackTrace/index.jsp",
        "portal_url": "https://www.hmm21.com",
    },
    "OOCL": {
        "name": "OOCL",
        "scac": "OOLU",
        "prefixes": {"OOLU"},
        "tracking_url": "https://www.oocl.com/eng/ourservices/eservices/cargotracking/Pages/cargotracking.aspx?ctn={ref}",
        "portal_url": "https://www.oocl.com",
    },
}

# Common carrier aliases users might type in Excel
_CARRIER_ALIASES: dict[str, str] = {
    "MAERSK": "MAERSK",
    "MAEU": "MAERSK",
    "SEALAND": "MAERSK",
    "HAMBURG SUD": "MAERSK",
    "MSC": "MSC",
    "MSCU": "MSC",
    "MEDITERRANEAN": "MSC",
    "CMA": "CMA_CGM",
    "CMA CGM": "CMA_CGM",
    "CMA-CGM": "CMA_CGM",
    "CMA_CGM": "CMA_CGM",
    "CMDU": "CMA_CGM",
    "APL": "CMA_CGM",
    "ANL": "CMA_CGM",
    "HAPAG": "HAPAG_LLOYD",
    "HAPAG LLOYD": "HAPAG_LLOYD",
    "HAPAG-LLOYD": "HAPAG_LLOYD",
    "HAPAG_LLOYD": "HAPAG_LLOYD",
    "HL": "HAPAG_LLOYD",
    "HLCU": "HAPAG_LLOYD",
    "ONE": "ONE",
    "ONEY": "ONE",
    "OCEAN NETWORK EXPRESS": "ONE",
    "NYK": "ONE",
    "MOL": "ONE",
    "COSCO": "COSCO",
    "COSU": "COSCO",
    "EVERGREEN": "EVERGREEN",
    "EGLV": "EVERGREEN",
    "YANG MING": "YANG_MING",
    "YANGMING": "YANG_MING",
    "YMLU": "YANG_MING",
    "ZIM": "ZIM",
    "ZIMU": "ZIM",
    "HMM": "HMM",
    "HDMU": "HMM",
    "OOCL": "OOCL",
    "OOLU": "OOCL",
}

# Common third-party container leasing prefixes (carrier cannot be inferred solely from prefix)
LEASED_PREFIXES: set[str] = {
    "TGHU", "TRLU", "CAIU", "TEMU", "TCNU", "TTNU", "TEXU", "GESU", "TRHU",
    "FSCU", "CRXU", "BMOU", "BEAU", "SEGU", "MAGU", "RFCU", "XINU",
}


@dataclass(frozen=True)
class ContainerValidation:
    raw: str
    normalized: str
    is_valid: bool
    expected_check_digit: int | None
    actual_check_digit: int | None
    prefix: str
    reason: str


def normalize_container_number(value: str | None) -> str:
    """Strip spaces/hyphens and uppercase a container number."""
    if not value:
        return ""
    return re.sub(r"[\s\-_]+", "", value.strip().upper())


def compute_iso6346_check_digit(first_ten: str) -> int:
    """Compute the ISO 6346 check digit for the first 10 characters (4 letters + 6 digits)."""
    if len(first_ten) != 10:
        raise ValueError("Expected 10 characters for ISO 6346 check digit calculation.")
    total = 0
    for idx, ch in enumerate(first_ten):
        if idx < 4:
            if ch not in _ISO_CHAR_VALUES:
                raise ValueError(f"Invalid owner/category character '{ch}' at index {idx}.")
            val = _ISO_CHAR_VALUES[ch]
        else:
            if not ch.isdigit():
                raise ValueError(f"Expected digit at index {idx}, got '{ch}'.")
            val = int(ch)
        total += val * (2**idx)
    remainder = total % 11
    return 0 if remainder == 10 else remainder


def validate_container_number(value: str | None) -> ContainerValidation:
    """Validate an ISO 6346 container number including its check digit."""
    norm = normalize_container_number(value)
    if not norm:
        return ContainerValidation(
            raw=value or "",
            normalized="",
            is_valid=False,
            expected_check_digit=None,
            actual_check_digit=None,
            prefix="",
            reason="Empty container number",
        )
    match = _CONTAINER_RE.match(norm)
    if not match:
        return ContainerValidation(
            raw=value or "",
            normalized=norm,
            is_valid=False,
            expected_check_digit=None,
            actual_check_digit=None,
            prefix=norm[:4],
            reason="Format must be 4 letters (4th U/J/Z) + 7 digits, e.g. MSKU1234567",
        )
    expected = compute_iso6346_check_digit(norm[:10])
    actual = int(norm[10])
    if expected != actual:
        return ContainerValidation(
            raw=value or "",
            normalized=norm,
            is_valid=False,
            expected_check_digit=expected,
            actual_check_digit=actual,
            prefix=norm[:4],
            reason=f"Check digit mismatch (expected {expected}, got {actual})",
        )
    return ContainerValidation(
        raw=value or "",
        normalized=norm,
        is_valid=True,
        expected_check_digit=expected,
        actual_check_digit=actual,
        prefix=norm[:4],
        reason="Valid ISO 6346",
    )


def normalize_carrier_code(carrier: str | None) -> str:
    """Normalize a user-supplied carrier name or SCAC into canonical registry key."""
    if not carrier:
        return ""
    cleaned = re.sub(r"\s+", " ", carrier.strip().upper())
    if cleaned in ("AUTO", "DETECT", "UNKNOWN", ""):
        return ""
    return _CARRIER_ALIASES.get(cleaned, cleaned.replace(" ", "_").replace("-", "_"))


def detect_carrier(container_no: str | None, explicit_carrier: str | None = None) -> tuple[str, str]:
    """Return (canonical_carrier_code, detection_note)."""
    explicit = normalize_carrier_code(explicit_carrier)
    if explicit:
        return explicit, "Explicit column"

    norm = normalize_container_number(container_no)
    prefix = norm[:4]
    if len(prefix) < 4:
        return "UNKNOWN", "Insufficient container prefix"

    for code, meta in CARRIER_REGISTRY.items():
        if prefix in meta["prefixes"]:  # type: ignore[operator]
            return code, f"Auto-detected from BIC prefix {prefix}"

    if prefix in LEASED_PREFIXES:
        return "LEASED", f"Leased box ({prefix}); specify Carrier column or use Terminal49"

    return "UNKNOWN", f"Unmapped BIC prefix {prefix}; specify Carrier column"


def get_carrier_scac(carrier_code: str) -> str:
    meta = CARRIER_REGISTRY.get(carrier_code)
    return str(meta["scac"]) if meta else ""


def get_carrier_tracking_url(carrier_code: str, reference: str) -> str:
    """Return a free direct carrier web tracking URL for manual/visual verification."""
    meta = CARRIER_REGISTRY.get(carrier_code)
    if not meta or not reference:
        return ""
    template = str(meta["tracking_url"])
    return template.format(ref=reference)

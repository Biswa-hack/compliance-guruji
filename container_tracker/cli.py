"""Command-line interface for export container tracking (Excel batch + single check)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .cache import TrackingCache
from .excel_io import create_input_template, process_excel_batch
from .iso6346 import CARRIER_REGISTRY
from .providers import build_providers_from_env
from .service import ContainerTrackingService


def load_dotenv_file(env_path: Path) -> None:
    """Load simple KEY=VALUE pairs from a .env file into os.environ (without overwriting existing vars)."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _build_service(args: argparse.Namespace) -> ContainerTrackingService:
    env_file = Path(args.env_file) if getattr(args, "env_file", None) else Path(__file__).resolve().parent / ".env"
    load_dotenv_file(env_file)
    cache_path = Path(args.cache_db) if getattr(args, "cache_db", None) else Path(__file__).resolve().parent / "tracking_cache.sqlite3"
    cache = None if getattr(args, "no_cache", False) else TrackingCache(cache_path)
    providers, terminal49 = build_providers_from_env(cache=cache)
    return ContainerTrackingService(
        providers=providers,
        terminal49=terminal49,
        cache=cache,
        cache_ttl_hours=0.0 if getattr(args, "no_cache", False) else float(args.cache_ttl_hours),
        demo=bool(getattr(args, "demo", False)),
    )


def cmd_init_template(args: argparse.Namespace) -> int:
    saved = create_input_template(args.output)
    print(f"Created sample input Excel template: {saved}")
    return 0


def cmd_batch(args: argparse.Namespace) -> int:
    service = _build_service(args)
    output_path = args.output
    if not output_path:
        inp = Path(args.input)
        output_path = str(inp.with_name(f"{inp.stem}_status{inp.suffix}"))

    saved, results = process_excel_batch(
        input_path=args.input,
        output_path=output_path,
        service=service,
        sheet_name=args.sheet,
    )
    print(f"Processed {len(results)} row(s) -> {saved}")
    for inp, res, iso_valid, _ in results:
        flag = "OK" if iso_valid else "INVALID-ISO"
        print(
            f"  [{flag}] {res.container_no or inp.booking_bl:<13} | {res.carrier:<11} | "
            f"{res.status:<30} | {res.location or '-'} | {res.query_source}"
        )
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    service = _build_service(args)
    res, iso_valid, note = service.track_one(
        container_no=args.container_no,
        explicit_carrier=args.carrier or "",
        booking_bl=args.bl or "",
    )
    print(f"Container     : {res.container_no} (ISO 6346 valid: {iso_valid})")
    print(f"Carrier       : {res.carrier} ({note})")
    print(f"Status        : {res.status} [{res.classifier or '-'}]")
    print(f"Timestamp     : {res.event_time or '-'}")
    print(f"Location      : {res.location or '-'} ({res.un_locode or '-'})")
    print(f"Vessel/Voyage : {res.vessel_voyage or '-'}")
    print(f"Next ETA/ETD  : {res.eta_etd or '-'}")
    print(f"Data Source   : {res.query_source}")
    if res.tracking_url:
        print(f"Tracking URL  : {res.tracking_url}")
    if res.error:
        print(f"Note / Error  : {res.error}")
    if res.milestones:
        print("\nMilestones:")
        for m in res.milestones:
            print(f"  - {m.event_time:<22} [{m.classifier or '-'}] {m.status_label:<28} {m.location_name}")
    return 0


def cmd_carriers(args: argparse.Namespace) -> int:
    env_file = Path(args.env_file) if getattr(args, "env_file", None) else Path(__file__).resolve().parent / ".env"
    load_dotenv_file(env_file)
    providers, terminal49 = build_providers_from_env()
    print("Supported Carriers & API Status:")
    for code, meta in CARRIER_REGISTRY.items():
        configured = code in providers and providers[code].is_configured()
        status = "CONFIGURED (Free Developer API)" if configured else "NOT CONFIGURED (Portal link fallback)"
        print(f"  {code:<12} | SCAC: {meta['scac']} | {status} | Portal: {meta['portal_url']}")
    t49_status = "CONFIGURED" if (terminal49 and terminal49.is_configured()) else "NOT CONFIGURED"
    print(f"\nOptional Multi-Carrier Fallback: Terminal49 = {t49_status} (Free tier: 10 active containers)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="track_containers",
        description="Free / Low-Cost Export Container Status Tracker (DCSA Carrier APIs + Excel Batch)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-template", help="Generate a starter Excel input file")
    p_init.add_argument("output", nargs="?", default="containers_input.xlsx", help="Path for template .xlsx")
    p_init.set_defaults(func=cmd_init_template)

    p_batch = sub.add_parser("batch", help="Read containers from Excel and export status workbook")
    p_batch.add_argument("input", help="Input .xlsx file path")
    p_batch.add_argument("-o", "--output", help="Output .xlsx file path (default: <input>_status.xlsx)")
    p_batch.add_argument("--sheet", help="Optional input worksheet name")
    p_batch.add_argument("--env-file", help="Path to .env credentials file")
    p_batch.add_argument("--cache-db", help="Path to SQLite cache database")
    p_batch.add_argument("--cache-ttl-hours", default=6.0, type=float, help="Cache TTL in hours (default: 6)")
    p_batch.add_argument("--no-cache", action="store_true", help="Bypass SQLite cache")
    p_batch.add_argument("--demo", action="store_true", help="Run with realistic offline DCSA simulator")
    p_batch.set_defaults(func=cmd_batch)

    p_check = sub.add_parser("check", help="Check a single container status from the terminal")
    p_check.add_argument("container_no", help="11-character container number (e.g. MSKU9070323)")
    p_check.add_argument("-c", "--carrier", help="Explicit carrier code/name (e.g. MAERSK, MSC, HAPAG_LLOYD)")
    p_check.add_argument("--bl", help="Optional Bill of Lading or Booking number")
    p_check.add_argument("--env-file", help="Path to .env credentials file")
    p_check.add_argument("--cache-db", help="Path to SQLite cache database")
    p_check.add_argument("--cache-ttl-hours", default=6.0, type=float, help="Cache TTL in hours (default: 6)")
    p_check.add_argument("--no-cache", action="store_true", help="Bypass SQLite cache")
    p_check.add_argument("--demo", action="store_true", help="Run with realistic offline DCSA simulator")
    p_check.set_defaults(func=cmd_check)

    p_carriers = sub.add_parser("carriers", help="Show supported carriers and which API keys are configured")
    p_carriers.add_argument("--env-file", help="Path to .env credentials file")
    p_carriers.set_defaults(func=cmd_carriers)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

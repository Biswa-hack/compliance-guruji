# Export Container Tracker (CLI + Excel-in / Excel-out)

A lightweight, **zero-subscription-cost (or nominal-cost)** batch container tracking tool built for **up to ~50 export containers/month** across global ocean carriers using **DCSA Track & Trace** carrier APIs, ISO 6346 check-digit validation, SQLite response caching, and direct carrier portal fallback links.

## How It Stays Free (or Nominal Cost)

1. **Free Carrier Developer APIs (DCSA Standard)** — Major ocean lines (Maersk, Hapag-Lloyd, CMA CGM, MSC, ONE) provide free Developer Portals with DCSA-compliant Track & Trace APIs for your own shipments.
2. **ISO 6346 Pre-Validation** — Catches typo'd container numbers locally *before* calling any API.
3. **BIC Prefix Auto-Detection** — Automatically identifies the shipping line from prefixes like `MSKU`, `HLXU`, `CMAU`, `MSCU`, `ONEU`, `EMCU`, `CSNU`, etc.
4. **6-Hour SQLite Quota Cache** — Repeatedly re-running your Excel sheet during the day uses cached results instead of burning carrier rate limits or aggregator credits.
5. **Optional Nominal Fallback (Terminal49)** — For leased containers (`TGHU`, `TRLU`, `CAIU`) or carriers without direct API credentials, plug in a `TERMINAL49_API_KEY` (Free tier covers up to 10 active containers simultaneously; Pay-As-You-Go starts around \$10/month).
6. **100% Free Portal Link Fallback** — Any container without API credentials still gets a clickable direct tracking URL in the output Excel.

## Quick Start (Test Immediately in Demo Mode)

Run from the workspace root using the existing `.venv`:

```powershell
# 1. Generate a starter Excel file
.\.venv\Scripts\python.exe container_tracker\track_containers.py init-template container_tracker\containers_input.xlsx

# 2. Run in --demo mode (offline DCSA simulator, no API keys needed)
.\.venv\Scripts\python.exe container_tracker\track_containers.py batch container_tracker\containers_input.xlsx --demo

# 3. Single container quick check
.\.venv\Scripts\python.exe container_tracker\track_containers.py check MSKU9070323 --demo
```

## Going Live with Real Free Carrier APIs

1. Copy `container_tracker\.env.example` to `container_tracker\.env`.
2. Register free developer apps on the portals for the carriers you ship with:
   - **Maersk**: https://developer.maersk.com (OAuth2 + `Consumer-Key`; link your Maersk Customer Code to your app for your export shipments)
   - **Hapag-Lloyd**: https://api-portal.hlag.com (`X-IBM-Client-ID` + `X-IBM-Client-Secret`)
   - **CMA CGM**: https://api-portal.cma-cgm.com (OAuth2 Client Credentials)
   - **MSC**: https://developer.msc.com (DCSA Track & Trace)
   - **ONE**: https://developer.one-line.com (DCSA Track & Trace)
   - **Terminal49 (Optional multi-carrier fallback)**: https://terminal49.com (Free up to 10 active containers)
3. Check which carriers are active:
   ```powershell
   .\.venv\Scripts\python.exe container_tracker\track_containers.py carriers
   ```
4. Run live batch tracking on your Excel file:
   ```powershell
   .\.venv\Scripts\python.exe container_tracker\track_containers.py batch my_exports.xlsx -o my_exports_status.xlsx
   ```

## Excel Input & Output Format

**Input `.xlsx` columns** (flexible case-insensitive headers):
- `Container No` (11-character ISO 6346 code, e.g. `MSKU9070323`)
- `Carrier` (optional — auto-detected from BIC prefix if blank)
- `Booking / BL No` (optional — recommended fallback for Maersk/Terminal49)
- `Export Ref / Invoice No` (optional — preserved in output)
- `Notes` (optional — preserved in output)

**Output `.xlsx` sheets**:
1. **`Container Status`** — Color-coded current export milestone (`Laden Gate-In`, `Loaded on Vessel`, `Vessel Departed`, `Discharged`, `Gate-Out`), Actual vs Estimated, Timestamp, Port/UNLOCODE, Vessel/Voyage, Next ETA/ETD, and clickable `Carrier Tracking URL`.
2. **`Milestone History`** — Full chronological event log for every tracked container.

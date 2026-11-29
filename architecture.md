# Architecture

```mermaid
flowchart LR
  subgraph Inputs
    U[Crowd reports<br/>one-tap Power out/back]
    H[ESP8266 nodes<br/>heartbeat + mains_lost]
    N[Utility notices<br/>planned maintenance only]
  end
  U --> T[Trust & anti-abuse<br/>rate limit, distinct device, outlier rejection]
  H --> D[Device service<br/>lost / silent / ok / low voltage]
  T --> O[Outage engine<br/>density-aware threshold]
  D --> O
  Z[Zone clustering<br/>geohash cells + loss-hour similarity] --> O
  O --> DB[(SQLite<br/>portable schema)]
  N --> DB
  DB --> M[Baseline model<br/>zone x weekday x hour]
  DB --> G[Optional GBM + isotonic calibration]
  M --> F[Forecast<br/>probability windows + confidence]
  G --> F
  F --> P[Planner<br/>run / charge windows, taka saved]
  P --> A[React PWA<br/>bn / en, dark / light, offline]
```

## Design decisions

| Topic | Decision | Why |
|---|---|---|
| Forecast output | Probability **windows** (e.g. "9–11 am, 62 %"), never exact times | Outages are not that predictable; honest uncertainty builds trust |
| Disclaimer | Shown beside every forecast | Predictions are estimates, not guarantees |
| Location | Coarse **geohash ≤ 5 chars** (~5 km). User models reject lat/lon (`extra="forbid"`) | Privacy by construction |
| Feeder zones | **Inferred** by clustering adjacent geohash cells whose loss-hours have Jaccard similarity ≥ 0.55 | The utility does not publish feeder maps |
| Outage threshold | `clamp(ceil(active_members / 2), 1, 3)` distinct devices | A sparse village can still log outages; a dense zone needs 3 |
| Hardware | Heartbeat + explicit `mains_lost` last-gasp packet | Distinguishes a real outage from ambiguous silence (Wi-Fi/ISP down) |
| Utility data | Admin form for planned maintenance + one example scraper that **fails gracefully** | Real utility sites change; the pipeline must not crash |
| ML | Baseline first (hierarchical shrinkage frequency), GBM only if it beats it by ≥1 % Brier **and** ECE ≤ 0.08 | Simple, explainable default; calibration reported |
| Anti-abuse | Trust score, per-user/IP rate limit, one device = one vote, outlier rejection, flapping guard | Crowd data is easy to game |
| Storage | stdlib `sqlite3`, `schema.sql` written to be PostgreSQL-portable | Zero-cost local run; easy migration |
| Auth | scrypt password hashes, HMAC-signed expiring tokens, sha256-hashed device keys | No third-party services needed |
| Planner | Pure function implemented twice (Python and JS) with a **parity test** on shared fixtures | The offline/demo site gives the same plan as the API |

## Report decision flow
1. Request validated (`bad_request`), user not flagged (`flagged`), trust ≥ 0.15 (`low_trust`).
2. Client id not already used by another account on the same zone (`shared_device`), not a repeat within the window (`duplicate`), per-user hourly cap (`rate_limited`), not flapping out/back (`flapping`).
3. Accepted signals are counted per **distinct client id**. When the zone's threshold is reached within the window, an outage is opened.
4. Reports far from the consensus are rejected as `outlier`.
5. Trust changes: +0.05 corroborated, −0.03 uncorroborated, −0.10 outlier. Reports from users below 0.30 are stored but not counted.

## Modes
* **Normal mode:** React → FastAPI → SQLite → model files.
* **Demo mode** (`npm run build:demo`): the same UI and the same planner logic run **entirely in the browser** on bundled synthetic data (`frontend/src/demo/demo-data.json`). That is what GitHub Pages serves. Reports and settings are kept in `localStorage`.

## Frontend structure
`src/lib/api.js` selects `apiReal.js` or `apiDemo.js` by the `VITE_DEMO` flag, so pages never know which backend they use. `public/sw.js` caches the app shell (stale-while-revalidate) and API GETs (network-first, cache fallback). Everything is hash-routed, so GitHub Pages needs no rewrite rules.

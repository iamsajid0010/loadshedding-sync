# API reference

Base URL: `http://localhost:8000` · interactive docs at `/docs` (FastAPI Swagger UI).
User endpoints need `Authorization: Bearer <token>`. Device endpoints need `X-API-Key: <key>`. Errors are `{"detail": "<code>"}`.

## Public
| Method | Path | Notes |
|---|---|---|
| GET | `/api/health` | `{ok, version}` |
| GET | `/api/meta` | disclaimer, threshold, model summary (baseline vs GBM, calibration) |
| GET | `/api/zones` | zones (merged ones hidden) with status |
| GET | `/api/zones/{id}` | status: `normal` / `outage` / `unknown`, active members, threshold |
| GET | `/api/zones/{id}/forecast?date=YYYY-MM-DD` | 24 hourly probabilities, windows, confidence, disclaimer |
| GET | `/api/zones/{id}/outages` | recent outages |
| GET | `/api/notices` | planned-maintenance notices |

## Auth and account
| Method | Path | Body |
|---|---|---|
| POST | `/api/auth/signup` | `{identifier, password, consent: true, geohash, language}` (consent required; geohash ≤ 5 chars) |
| POST | `/api/auth/login` | `{identifier, password}` → `{token, user}` |
| GET | `/api/me` | current user |
| PATCH | `/api/me/settings` | `{generator_lph, fuel_price, language, zone_id}` |
| GET/POST/DELETE | `/api/me/loads[/{id}]` | `{name, power_kw, hours}` appliance loads |

## Reports and plan
| Method | Path | Body |
|---|---|---|
| POST | `/api/reports` | `{kind: "out"\|"back", client_id}` → accepted flag, reason code, zone status |
| POST | `/api/plan` | `{date?, loads?: [...]}` → forecast, run/charge windows, headline, fuel litres and taka saved |

Rejection reasons: `bad_request, flagged, low_trust, shared_device, duplicate, rate_limited, flapping, outlier`.

## Hardware nodes
```bash
curl -X POST $BASE/api/device/heartbeat -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
     -d '{"mains_ok": true, "voltage": 221.4, "battery_v": 4.1}'
curl -X POST $BASE/api/device/mains_lost -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
     -d '{"battery_v": 4.0}'
```
Limit: 12 requests/min per device. The response reports the node state (`ok`, `lost`, `silent`, `low_voltage`).

## Admin (admin account only)
`GET /api/admin/overview` · `GET/POST/DELETE /api/admin/notices` · `POST /api/admin/scrape` (graceful-fail example scraper) ·
`GET/POST/DELETE /api/admin/devices` (key shown once) · `GET /api/admin/reports` · `GET /api/admin/reporters` ·
`POST /api/admin/reporters/{id}/flag` · `POST /api/admin/cluster` (re-infer feeder zones).

# ⚡ LoadShedding Sync · লোডশেডিং সিঙ্ক

**Know early. Plan ahead. / আগে জানুন, আগে প্ল্যান করুন।**
A free, local-first outage tracker and planner for small businesses in Bangladesh (factories, poultry farms, freelancers, village shops).
Crowd reports + optional ESP8266 nodes → inferred feeder zones → **probability windows** (never exact times) → an action plan with **taka saved on generator fuel**.

> All data in this repository is **synthetic**. Predictions are probabilistic estimates, not guarantees.

| Splash | Dashboard (বাংলা, dark) | Dashboard (light) | Planner |
|---|---|---|---|
| ![](docs/screenshots/03-splash-final.png) | ![](docs/screenshots/08-dashboard-bn-dark.png) | ![](docs/screenshots/09-dashboard-bn-light.png) | ![](docs/screenshots/11-planner.png) |

More: [splash frames](docs/screenshots/01-splash-line.png) · [reduced-motion frame](docs/screenshots/04-splash-reduced-motion.png) · [consent screen](docs/screenshots/07-consent-dark.png) · [English](docs/screenshots/10-dashboard-en-dark.png) · [admin](docs/screenshots/13-admin-notices.png) · [model calibration](docs/screenshots/14-admin-model.png)

## 🌐 Put the website live on GitHub Pages (বাংলায়)

**পদ্ধতি ১ – GitHub Actions (প্রস্তাবিত, স্বয়ংক্রিয়):**
1. GitHub-এ নতুন রিপো বানান (যেমন `loadshedding-sync`), তারপর নিচের "Push to GitHub" কমান্ডগুলো চালান।
2. রিপোতে **Settings → Pages → Build and deployment → Source = GitHub Actions** দিন।
3. **Actions** ট্যাবে "Deploy demo to GitHub Pages" শেষ হলে সাইট চালু: `https://<your-username>.github.io/<repo-name>/`
   (প্রথমবার ব্যর্থ হলে Source ঠিক করে "Re-run all jobs" চাপুন।)

**পদ্ধতি ২ – প্রিবিল্ট ব্যাকআপ (Actions ছাড়াই):** এই জিপে `docs/` ফোল্ডারে আগে থেকেই বিল্ড করা ডেমো সাইট আছে।
**Settings → Pages → Source = Deploy from a branch → Branch `main`, folder `/docs`** দিন। ১–২ মিনিটে সাইট চালু।

The live site runs in **demo mode**: the whole app (reports, forecast, planner, admin) runs in the browser on bundled synthetic data, so GitHub Pages needs no server. For real use, run the backend (below).

## Run locally

```bash
# Backend (Python 3.10+)
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r backend/requirements-dev.txt
python scripts/generate_synthetic_data.py --reset --train  # fake data + trained model
cd backend && uvicorn app.main:app --reload                # http://localhost:8000/docs

# Frontend (Node 18+), new terminal
cd frontend
npm install
cp .env.example .env.local          # VITE_API_URL=http://localhost:8000
npm run dev                         # http://localhost:5173
# Browser-only demo instead:  npm run build:demo && npm run preview
```
Demo logins (after generating data): `demo.mirpur.1@example.com` / `demo1234`, admin `admin@example.com` / `admin1234`. **Change `SECRET_KEY` and the admin password before any real deployment.**

Tests: `python -m pytest backend/tests -q` · `cd frontend && npm test` · model report: `python scripts/evaluate_model.py`

## Push to GitHub
```bash
unzip loadshedding-sync.zip && cd loadshedding-sync
git init -b main
git add .
git commit -m "LoadShedding Sync MVP"
git remote add origin https://github.com/iamsajid0010/loadshedding-sync.git
git push -u origin main
```
(Create the empty repo `loadshedding-sync` on github.com first; if you pick another name, change the URL. The Pages workflow reads the repo name automatically.)

## Optional backend hosting (free)
`render.yaml` deploys the API to Render's free tier (sleeps when idle; disk is ephemeral, so synthetic data is regenerated on start). Set `CORS_ORIGINS` to your Pages URL and build the frontend with `VITE_API_URL=<your render url>` in non-demo mode.

## Architecture
```mermaid
flowchart LR
  U[Crowd reports] --> T[Trust & anti-abuse] --> O[Outage engine]
  H[ESP8266 nodes<br/>heartbeat + mains_lost] --> D[Device service] --> O
  Z[Zone clustering] --> O --> DB[(SQLite)]
  N[Planned-maintenance notices] --> DB
  DB --> M[Baseline + calibrated GBM] --> F[Forecast windows] --> P[Planner] --> A[React PWA bn/en]
```
Details: [docs/architecture.md](docs/architecture.md) · [docs/api.md](docs/api.md) · [docs/demo-script.md](docs/demo-script.md) · [hardware/wiring.md](hardware/wiring.md)

## Design choices (recorded instead of asking)
* **Windows, not exact times**, with a confidence badge and a disclaimer next to every forecast.
* **Privacy:** consent screen; only a coarse geohash (≤5 chars, ~5 km) is stored; the API rejects lat/lon.
* **Feeder zones are inferred** by clustering adjacent cells with similar loss-hours.
* **Density-aware threshold** (default 3 distinct devices; fewer in sparse zones).
* **Hardware** sends heartbeat + `mains_lost`, so a real outage differs from silence. Never wire mains to the board ([wiring.md](hardware/wiring.md)).
* **Utility data:** planned maintenance only, via admin form and one example scraper that fails gracefully.
* **ML:** baseline first; the gradient-boosting model is used only if it beats the baseline Brier score by ≥1 % with ECE ≤ 0.08. Calibration table in Admin → Model.
* **Anti-abuse:** trust score, rate limits, one device = one vote, outlier rejection, flapping guard.
* **Fuel savings:** expected generator litres = Σ p(hour) × litres/hour × share of load that needs the generator.
* Accessibility: WCAG AA contrast audited automatically in both themes and both languages; `prefers-reduced-motion` shows a static final splash frame.

## Honest limitations
* **Synthetic data only.** Forecast quality on real Bangladeshi feeders is unknown until real reports and nodes exist.
* The live Pages site is a **demo**: reports and settings live in your browser only, nothing is shared between users. Real multi-user use needs the backend.
* Feeder zones are statistical guesses, not the utility's actual feeders. The example scraper targets a placeholder page; real utility sites need their own scraper.
* Hardware sketch and wiring are not field-tested; build only with certified, isolated parts.
* Free Render tier sleeps and loses its disk; use a persistent disk or PostgreSQL (the schema is portable) for real use.
* Environment limits when this was built: FastAPI routers could not be executed in the build sandbox (no package install). The service layer is tested (53 tests); the router tests run in CI (`.github/workflows/ci.yml`) and locally once dependencies are installed. The Vite build was verified through an equivalent esbuild + Tailwind pipeline; CI runs the real `vite build`.

## Roadmap
SMS/WhatsApp alerts · PostgreSQL + Alembic · more planned-maintenance scrapers · feeder-map import · per-appliance scheduling · push notifications · Bangla voice prompts.

## License
MIT © 2026 Sajidur Rahman

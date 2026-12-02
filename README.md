# BloodBridge: Intelligent Emergency Blood Donor Matching

> **The right donor, not every donor.**

## The problem

When an emergency blood request comes in, hundreds of people are willing to help, but only a few are **suitable**: the right blood group *for that component*, available right now, close enough to arrive before the deadline, and eligible to donate. Social-media broadcasts reach everyone. Most can't help, people who can't donate travel anyway and are turned away, donors burn out from constant alerts, and fake requests erode trust.

BloodBridge finds the few suitable donors fast. It pages them in small, predictable **waves**, coordinates them on a live map, protects their privacy, and leaves the final donation decision to **authorised medical staff**.

---

## Quick start

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env              # optional; sensible defaults are built in
python manage.py migrate
python manage.py seed_demo        # Bengaluru: 2,000 donors, 6 verified hospitals, trains the ML model
python manage.py runserver
```

Open <http://127.0.0.1:8000>.

| Role | Username | Password |
|---|---|---|
| Hospital staff (Southfield Medical Centre, Jayanagar) | `staff1` (…`staff6` for the other hospitals) | `bloodbridge` |
| Donor (O−, Jayanagar) | `asha` | `bloodbridge` |
| Admin (Django admin at `/admin/`) | `admin` | `admin12345` |

Run the tests with `pytest` (425 tests).

Other commands:

| Command | What it does |
|---|---|
| `python manage.py train_model` | Retrain the show-up model. Prints ROC-AUC and feature importances, and appends real recorded outcomes to the synthetic history. |
| `python manage.py purge_closed_data` | Privacy clean-up: deletes location trails and masked-relay links of requests closed more than 24 h ago. Schedule it hourly. |
| `python manage.py run_orchestrator` | Optional headless loop that re-evaluates active requests when no console is open. |

---

## Architecture

```mermaid
flowchart LR
    subgraph Users
        D[Donor<br/>phone / browser]
        H[Hospital staff<br/>console + scanner]
        A[Admin]
    end

    subgraph Django["Django 5 (templates + HTMX + Alpine.js)"]
        ACC[accounts<br/>User + role]
        DON[donors<br/>registration, inbox, QR pass]
        HOS[hospitals<br/>console, demo mode, scan & screen]
        REQ[requests<br/>BloodRequest, OTP, EventLog]
        ANA[analytics<br/>metrics, shortage forecast]
        SIM[simulator<br/>seed_demo, tick engine, baseline]

        subgraph MATCH["matching (core engine)"]
            CMP[compatibility.py]
            ELG[eligibility.py]
            ETA[eta.py]
            ML[model.py<br/>GradientBoosting]
            SCR[scoring.py]
            ORC[orchestrator.py<br/>wave paging]
            PRV[privacy.py]
        end

        NOT[notifications<br/>channel interface]
    end

    subgraph Providers["Swappable providers (mock today)"]
        SMS[SMS<br/>Twilio / Exotel]
        VOI[Voice IVR<br/>EN / HI / KN]
        REL[Masked relay]
    end

    DB[(SQLite<br/>PostGIS-ready)]
    OSM[OpenStreetMap tiles<br/>Leaflet]

    D --> DON
    H --> HOS & REQ
    A --> ACC
    REQ -->|OTP verified| ORC
    HOS -->|2 s HTMX poll = tick| ORC
    SIM -->|accelerated clock| ORC
    ORC --> SCR --> CMP & ELG & ETA & ML
    ORC --> NOT --> SMS & VOI & REL
    ORC --> DB
    HOS --> OSM
```

**Design choices**

- **Services layer.** Views are thin. All business logic lives in `services.py` modules and in the `matching` engine, which has no views.
- **No Celery or Redis.** The engine is clock-driven: every function takes an explicit `now`. The console's 2-second HTMX poll calls `tick()`, which advances real requests, or the simulator's accelerated clock, in small steps. The same production code runs in the demo and in real use. `run_orchestrator` covers the case where no browser is open.
- **PostGIS-ready.** Coordinates are plain floats and every geo operation goes through `matching/geo.py` (haversine, bounding box, geohash). Moving to `PointField` + `ST_DWithin` touches one module.
- **Providers behind interfaces.** `notifications/channels/base.py` defines `NotificationChannel` and `RelayProvider`. The mocks log instead of sending. Set `SMS_PROVIDER=twilio` and register a class to go live.

---

## How matching works

### 1. Compatibility (component-aware): `matching/compatibility.py`

| Component | Rule |
|---|---|
| **Red cells** | Donor ABO antigens ⊆ recipient antigens. Rh− recipients only get Rh− cells. O− is the universal donor. |
| **Plasma** | Reversed: recipient antigens ⊆ donor antigens, and Rh is irrelevant. AB is the universal plasma donor. |
| **Platelets** | Plasma-style ABO (platelets are suspended in plasma). Rh− recipients get Rh− units (trace red cells, anti-D risk). ABO-identical units are preferred. |
| **Whole blood** | ABO-identical plus the red-cell Rh rule. |
| **Bombay (Oh)** | Recipients get red cells only from Bombay donors. Bombay donors are reserved for Bombay patients and never paged for routine requests. |

The tests check every donor × recipient × component combination against hand-written reference tables.

### 2. Eligibility pre-screen: `matching/eligibility.py`

Every threshold lives in one dict, `settings.ELIGIBILITY_RULES`:

- age 18–65 and weight ≥ 45 kg
- minimum gap since the last donation, by sex and component (whole blood: 90 days male, 120 days female; platelets and plasma: 14 days)
- active deferrals, consent and active profile
- **fatigue protection**: no page within 12 h of the last one

Each rule returns `RuleResult(passed, reason, confidence)`, so the UI can say exactly why someone was or wasn't paged. Borderline cases pass with reduced confidence (weight near the limit, age near 65, a donation date that can't be verified). **This is pre-screening only**, and the UI says so wherever it shows these checks.

### 3. ETA: `matching/eta.py`

`haversine × 1.4 road factor ÷ Bengaluru speed for that hour` (12 km/h at the evening peak, 32 km/h at night). It is one function, `estimate_eta_minutes`, with the OSRM call to replace it documented inline.

### 4. Show-up model: `matching/model.py`

The model is trained on 30,000 synthetic page→response records. The features are distance, ETA, hour of day, whether the page falls in the donor's availability window, past response rate, average response time, days since last paged, and urgency.

A `GradientBoostingClassifier` (ROC-AUC ≈ 0.79, well calibrated) is saved with joblib. Screening outcomes recorded in the app are appended when you retrain.

```
match_score = show_up_probability × eligibility_confidence × time_factor
```

- `eligibility_confidence` includes clinical preference: identical type 1.0, compatible 0.92. This keeps O− for when it's really needed.
- `time_factor` applies urgency-aware proximity (critical requests favour donors who arrive sooner) and an exponential penalty for arriving after the deadline.

### 5. Wave orchestrator: `matching/orchestrator.py`

1. **Wave sizing.** Rank eligible donors by score and page the **smallest prefix** whose summed show-up probability reaches `units_needed × 1.5`.
2. **Silent donors decay (Bayesian).** A donor who hasn't replied counts as
   `p·e^(−t/τ) / (p·e^(−t/τ) + 1 − p)`, where τ is their typical response time. Silence is evidence.
3. **Hysteresis.** The next wave is sent only when `confirmed + still-expected < units_needed`, checked at most every `REEVALUATE_EVERY_S`. Silent donors time out after 10 minutes.
4. **Pool exhausted.** If the remaining pool can't cover the gap, the search radius widens automatically (12 → 20 → 30 → 45 km).
5. **Filled.** When confirmed ≥ units, the request is marked **FILLED** and everyone still awaiting gets a *"Stand down, thank you"* in their language.
6. **Deferral re-opens.** If a confirmed donor is **deferred at screening**, the request re-opens and a new wave goes out.
7. **Rare types.** Bombay phenotype, or fewer than 8 eligible donors, triggers the rare-type protocol: stepwise radius escalation, logged as ESCALATION events.

Every decision is written to `EventLog`, which is the live event feed in the console.

### 5b. Donor-initiated help and live tracking

- **Emergency near you.** Besides the donors the orchestrator pages, every eligible, compatible donor within 45 km sees each open verified request on their dashboard as an emergency card ("Are you available?"). Accepting it (`orchestrator.volunteer`) creates an accepted match, and the hospital sees it immediately. Fatigue protection is skipped here, because it limits how often *we alert* someone, not whether they may offer help.
- **Track status.** Accepted → On the way → Arrived → Donated. The donor taps *I'm on my way* or *I've arrived*, or withdraws with *I can't make it* (which re-opens the request and re-pages if needed). Staff scanning the QR pass records the outcome. The console shows an acceptance banner, a live status row per donor, and a moving marker.
- **No GPS.** Positions are estimated (`matching/tracking.py`): approximate home, then straight-line progress toward the hospital from the time since departure and the ETA.
- **Names.** Hospitals see the donor's first name and last initial (e.g. "Asha R.") only **after** they accept. Before that, donors are anonymous.

### 6. Fraud protection

A request starts as `PENDING_VERIFICATION`. A 6-digit OTP is sent to the hospital's registered number; it is stored hashed, expires after 10 minutes, and allows 5 attempts. It is printed to the console and shown in the UI in demo mode. Activation also requires `Hospital.is_verified`. The seed includes an unverified clinic to demonstrate a refused activation. Donors see a **"Verified by <Hospital>"** badge.

### 7. Shortage forecast: `analytics/forecast.py`

The forecast uses damped Holt smoothing with weekly seasonality, multiplied by last year's ratio for the same window. That ratio captures the monsoon and dengue platelet ramp. The page has a "Dengue-season preview" toggle so you can see the spike in any month, and a **Pre-alert** button that notifies eligible donors of that exact type by SMS or in-app (never a voice call), at most once a week.

---

## Privacy design

| What | How |
|---|---|
| Identity | Hospitals see `Donor A7F2`, never a name. The console never renders usernames or phone numbers, and a test enforces this. |
| Location before acceptance | Only a **geohash-6 cell** (≈1.2 × 0.6 km), drawn as a faded circle. Home locations are stored rounded to about 110 m. |
| After acceptance | ETA plus a moving marker while travelling, and a **masked relay number** (expires after 3 h). Real numbers are never shown. |
| Retention | `purge_closed_data` deletes location trails (`LocationPing`), relay sessions and last positions **24 h after a request closes**, and logs a PRIVACY event. Model features are kept because they contain no location or contact data. |
| Consent | Required to be paged and can be withdrawn anytime from the profile. |
| Fatigue | At most one page per 12 h, availability windows respected, stand-down sent as soon as a request fills. |

The public `/privacy/` page explains all of this to donors.

---

## The 3-minute demo script for judges

**Before you start:** run `seed_demo`, then open two browser windows: staff (`staff1`) and the donor on a phone-sized window (`asha`).

| Time | Do | Say |
|---|---|---|
| 0:00 | Landing page | "When a hospital needs O− in an emergency, WhatsApp forwards reach thousands. Most can't help. BloodBridge finds the right donor, not every donor." |
| 0:20 | Staff → **New request** → fill the form → OTP screen | "Requests are verified at source: only verified hospitals, confirmed by a one-time code. An unverified clinic's request is refused." (Optional: cancel and go back.) |
| 0:40 | Console → **Run emergency simulation** at Southfield, **20×** | "O− red cells, 4 units, critical. Of 64 O− donors in the city, 29 are nearby and eligible. Wave 1 pages just **9** of them, enough for 4 × 1.5 expected show-ups." |
| 1:00 | Point at the map and queue | "Paged donors appear only as approximate areas. Their names, phone numbers and exact locations stay hidden. The queue is ranked by our show-up model." |
| 1:15 | Donor window → Asha's inbox → **I can go now** → QR pass | "Asha sees a *Verified by Southfield* badge, accepts, and gets a QR pass, directions and a masked relay number." |
| 1:30 | Optional: as staff3 (Whitefield), raise a real O− request with OTP. Asha sees it under **Emergency requests**, accepts, taps **I'm on my way**, and the Whitefield console shows "Asha R. accepted the request" with live status. | "Any verified O− request near Asha reaches her dashboard, and the hospital sees her coming." |
| 1:35 | Back on the console: units confirmed rising, stand-down event | "As soon as 4 are confirmed, everyone else is thanked and stood down. No wasted trips." |
| 1:50 | **Demo mode** (dark command centre) | Countdown, confirmed counter, radar map. |
| 2:10 | **Scan pass** → enter Asha's code → **Donated** | "Clinicians make the final call. The outcome feeds back into the model. If a donor is deferred at screening, the request re-opens and pages a new wave automatically." |
| 2:30 | Results card | "Compared with a naive broadcast: about **5× fewer donors contacted**, **zero ineligible donors** paged, and most **wasted trips avoided**." |
| 2:45 | Forecast → **Dengue-season preview** → Platelets | "And we look ahead: platelet demand climbs in the dengue season, so we pre-alert eligible donors before the shortage." |

---

## Project structure

```
bloodbridge/            settings (ELIGIBILITY_RULES, MATCHING), urls
apps/
  accounts/             User(role), login, role guards, template tags (icons, chips)
  donors/               Donor, Deferral, registration wizard, self-check, inbox, QR pass
  hospitals/            Hospital, console + live map, demo mode, QR scan & screening
  requests/             BloodRequest, EventLog, request form, OTP service
  matching/             compatibility, eligibility, eta, features, model, scoring,
                        orchestrator, privacy, geo  + train_model / purge / run_orchestrator
  notifications/        Notification inbox/log, channel interfaces, mock SMS/voice/relay, EN/HI/KN scripts
  analytics/            HistoricalDemand, forecast, analytics + forecast pages
  simulator/            seed_demo, tick engine, naive-broadcast baseline, city data
templates/  static/  tests/
```

## Design system

| Element | Value |
|---|---|
| Fonts | Plus Jakarta Sans (UI and headings), JetBrains Mono (demo numbers) |
| Surfaces | Canvas `#F6F7F9`; white cards with 1 px `#E4E7EC` borders and 14 px radius |
| Colour | Crimson `#B42318` used sparingly; landing hero in oxblood `#8A1027` |
| Status chips | green, blue, amber and grey pairs |
| Demo mode | `#0B0D12` background, `#12151C` cards |
| Icons | Lucide-style inline stroke SVGs |
| Style rules | No gradients, no emojis; 44 px touch targets; labelled form fields; tables behind every chart |

The landing illustration is an original inline SVG.

## Future work

- **OSRM routing**: replace `estimate_eta_minutes` with a self-hosted OSRM `/route` call, and draw real route geometry.
- **Real Twilio / Exotel integration**: SMS, IVR voice with DTMF callbacks, and a number-masking relay behind the existing interfaces.
- **e-RaktKosh API integration**: check blood-bank inventory before paging, and sync donation records.
- **Rare Donor Registry link**: automatic escalation for Bombay and other rare phenotypes beyond the city.
- PostGIS, Celery beat for the orchestrator and purge job, WebSockets in place of polling, and real GPS sharing from the donor's phone (opt-in, with the same 24 h purge).

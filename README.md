# DressMe — A Wardrobe-Centred AI Fashion Assistant

> **From closet data to better decisions.** DressMe helps users *use the wardrobe they already own* before buying anything new. It combines computer vision, vector retrieval, learned outfit compatibility, personalisation, a rule-constrained purchase score, a guarded LLM agent (**Cher**) and an experimental virtual try-on.

**Status:** research prototype (student project, team engineering / AI & data science).
**Not** production-ready. It does not prove user benefit, reduced overconsumption or environmental impact.

---

## Table of contents

1. [Core idea](#1-core-idea)
2. [Evidence legend and project status](#2-evidence-legend-and-project-status)
3. [Architecture](#3-architecture)
4. [Project structure](#4-project-structure)
5. [Installation](#5-installation)
6. [Running the project](#6-running-the-project)
7. [Modules in detail](#7-modules-in-detail)
8. [Key identifiers and conventions](#8-key-identifiers-and-conventions)
9. [API quick reference](#9-api-quick-reference)
10. [Testing](#10-testing)
11. [Adding your own module](#11-adding-your-own-module)
12. [Known limitations](#12-known-limitations)
13. [Ethics, privacy and responsible AI](#13-ethics-privacy-and-responsible-ai)
14. [Validation roadmap](#14-validation-roadmap)
15. [Common pitfalls](#15-common-pitfalls)
16. [References and credits](#16-references-and-credits)

---

## 1. Core idea

The system supports three linked decisions:

```
organise(W_u)  ->  wear(W_u, p_u, c)  ->  buy?(q, W_u, p_u, c)
 understand         reuse garments        justify an acquisition
 possessions
```

- `W_u`: the user's wardrobe, `p_u`: the evolving style profile, `c`: context (occasion, weather, budget), `q`: a candidate product.
- **Design principle:** the LLM never owns numbers, budgets, IDs or facts. It plans and phrases; deterministic code computes and verifies.
- **Goal:** purchase recommendations that depend on existing ownership and outfit usefulness, with inspectable reasons. The goal is *not* to maximise conversions.

---

## 2. Evidence legend and project status

The technical report tags every claim:

| Tag | Meaning |
|---|---|
| **[O]** | Observed: measured or demonstrated in a documented test or log |
| **[I]** | Implemented or described: software behaviour|
| **[P]** | Proposed: future extension or evaluation |

| Subsystem | Status | Claim level |
|---|---|---|
| P1 Perception | Four pretrained models integrated, typed output, smoke tests | [O] / [I] |
| P2 Personalisation | Quiz, taste vector, budget, purchases integrated | [I] |
| M3 Compatibility | Siamese MLP + calibration + similarity + XAI integrated; **no audited held-out AUC supplied** | [I] |
| M4 Outfits | Integrated; tool completion observed, no quality labels | [I] |
| M5 Gaps / Coverage | Integrated | [I] |
| M6A My Shops | Integrated with Tunisian catalogue | [I] |
| P6 Should I Buy | Scoring, hard rules, tests; weights are placeholders | [O] / [I] |
| Cher agent | Control flow documented; 26 real requests analysed | [O] |
| VTO / Mirror | Prototype on Kaggle T4; fidelity problems; no numeric metric | [I] / [O] qualitative |
| User benefit | No controlled study | [P] |

### The only consolidated operational evaluation (Cher, 3–5 Nov 2026)

| Metric | Value |
|---|---|
| Requests | 26 (3 sessions, 1 hashed user, English only) |
| Usable replies | 17 / 26 (65.4%, Wilson 95% CI 46–81%) |
| Provider-related failures | 9 / 26 (34.6%) — quota, overload, connection, fallback exhaustion |
| Final answers rejected by verifier | 5 / 17 (29.4%) |
| Latency p50 / p90 / mean | 41.0 s / 244.0 s / 80.2 s |
| Share of time spent in LLM (incl. waits) | about 89% |
| Tokens | 315,686 over 171 LLM calls (about 12,142 per request) |

These are development probes (including deliberately impossible budgets and broken links). They cannot estimate population-wide success.

---

## 3. Architecture

```
React / Vite  (Closet | Looks | Mirror | Shop | Cher | Should I Buy)
        |   fetch(..., credentials: 'include')  + session cookie
        v
FastAPI gateway  (auth, user scope, Pydantic contracts)
  |-- /p1/auth             session -> user UUID
  |-- /p1/items            P1 perception, wardrobe storage
  |-- /p1/personalization  P2 quiz, taste vector, budget
  |-- /m3                  compatibility, similarity, XAI
  |-- /m4                  outfit generation
  |-- /gaps                M5 gaps + wardrobe coverage
  |-- /m6a                 Tunisian product catalogue
  |-- /api/purchase        P6 Should I Buy
  |-- /p1/tryon            VTO (Kaggle T4 bridge)
  `-- /p1/outfits          saved looks, favourites, worn events
        |
        |-- PostgreSQL 16 + pgvector   (users, items, 768D vectors, looks, quiz, budget)
        |-- .private_wardrobe/         (private images and renders)
        |-- artifacts/ and catalog/    (model weights, calibrations, product index)
        `-- Kaggle T4 worker via Gradio (VTO only)
```

The architecture is **modular and contract-first**: pretrained visual models create reusable features, domain logic builds constrained candidates, learned compatibility ranks, deterministic scoring decides purchases, and an LLM only orchestrates verified tools. Arrows describe service dependencies, not a physical microservice deployment.


## 4. Project structure

> Paths are reconstructed from the transferred module guide (31 Oct 2026) and the P6 hand-off. **The real repository and `http://127.0.0.1:8000/docs` are the source of truth.** Items marked *(verify)* were not confirmed in the inspected archives.

```
IntegrationDressMe/
├── dressmebackend/
│   ├── app/
│   │   ├── main.py                        # FastAPI app, router registration
│   │   ├── api/routes/                    # HTTP endpoints, one file per feature
│   │   │   ├── auth.py                    # register / login / me / logout
│   │   │   ├── wardrobe.py                # P1 items
│   │   │   ├── closet_preview.py          # upload preview + cut-out
│   │   │   ├── personalization.py         # P2
│   │   │   ├── compatibility.py           # M3 (service dependency)
│   │   │   ├── m4.py                      # M4 generates outfits
│   │   │   ├── outfits.py                 # persisted looks (different from m4.py)
│   │   │   ├── gaps.py                    # M5
│   │   │   ├── market.py                  # M6A
│   │   │   ├── tryon.py                   # VTO
│   │   │   └── purchase.py                # P6
│   │   ├── contracts/                     # Pydantic models (item, outfit, gap, product, purchase)
│   │   ├── core/
│   │   │   ├── auth_session.py            # require_user, HMAC cookie, PBKDF2
│   │   │   └── p1_config.py               # P1 config, image root
│   │   ├── db/
│   │   │   ├── database.py                # PostgreSQL connection (psycopg)
│   │   │   ├── wardrobe_repository.py     # items + images + vectors
│   │   │   ├── outfits_repository.py      # looks, favourites, wears
│   │   │   └── compatibility_repository.py# M3 pair cache
│   │   ├── modules/
│   │   │   ├── perception/                # P1 ML pipeline
│   │   │   ├── segmentation/              # SegFormer display cut-outs
│   │   │   ├── personalization/           # style vectors (Eya)
│   │   │   ├── compatibility/             # M3: Siamese, similarity, XAI
│   │   │   ├── recommendation/            # M4 + M6A service
│   │   │   ├── gaps/                      # M5 + coverage
│   │   │   ├── market/                    # market normalisation / access
│   │   │   └── purchase/                  # P6 Should I Buy
│   │   └── services/                      # P2 orchestration, VTO bridge, VTO sessions
│   ├── artifacts/
│   │   ├── m3/                            # Siamese weights + calibrators + thresholds
│   │   └── purchase/                      # optional purchase_config.json / ordinal artefact
│   ├── catalog/                           # product records + vectors (Tunisian market)
│   ├── .private_wardrobe/                 # private photos and renders (NOT in the DB dump)
│   ├── infra/compose.p1.yml               # PostgreSQL + pgvector (Docker)
│   ├── scripts/                           # install, checks, preload, p6_diagnose.py
│   └── tests/                             # module + integration tests
├── dressmefrontend/
│   ├── src/
│   │   ├── App.jsx                        # React routes
│   │   ├── contexts/AuthContext*          # current user
│   │   ├── pages/                         # Landing, Auth, Closet, Mirror, Looks, Profile, Shop,
│   │   │                                  # StyleQuiz, ChatWithCher, ShouldIBuyPage
│   │   ├── components/                    # OutfitGenerator, WardrobeGaps, M3Explain, ProductCards...
│   │   ├── api/                           # M3/M4/M5 clients
│   │   ├── services/                      # shared HTTP client, personalization.js, purchase.js
│   │   └── assets/
│   ├── vite.config.js                     # dev proxy (includes /api/purchase)
│   └── package.json
└── cher/  (verify)                        # agent: nlu, agent loop, toolbox, backends, verify_final,
                                           # telemetry (assistant_metrics.jsonl)
```

**File-name warning:** `routes/m4.py` *generates* outfits; `routes/outfits.py` manages *persisted looks*. They are unrelated.

**Recommended reading order:**
`app/main.py` → `core/auth_session.py` → `contracts/item.py` → `services/personalization_service.py` → `modules/compatibility/service.py` → `modules/recommendation/m4_service.py` → `modules/gaps/engine.py` → `modules/gaps/coverage.py` → `modules/purchase/scoring.py`.

---

## 5. Installation

### 5.1 Prerequisites

| Tool | Notes |
|---|---|
| Python 3.10+ | Backend (venv recommended) |
| Node.js 18+ and npm | Frontend (Vite) |
| Docker | For PostgreSQL 16 + pgvector |
| Git | |
| (Optional) Kaggle account with T4 GPU | Only for the Virtual Try-On worker |
| (Optional) LLM API keys | Only for Cher (Groq, Qwen, OpenRouter, Gemini as configured) |

The prototype was developed on Windows / PowerShell with a CPU-only laptop (Ryzen 7 7730U, no CUDA GPU). Linux/macOS commands are given in parallel.

### 5.2 Clone

```bash
git clone <your-repo-url> IntegrationDressMe
cd IntegrationDressMe
```

### 5.3 Database (PostgreSQL 16 + pgvector)

```bash
cd dressmebackend
docker compose -f infra/compose.p1.yml up -d
```

Restore the demo data if you have `dressme_demo.dump` (4 demo accounts, 76 items, 23 looks at the last check):

```bash
pg_restore --no-owner --clean --if-exists -d <DATABASE_URL> dressme_demo.dump
```

> The dump does **not** contain photos. Copy the `.private_wardrobe/` folder separately, otherwise item images will be missing.

### 5.4 Backend

```powershell
# Windows PowerShell
cd .\dressmebackend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt        
```

```bash
# Linux / macOS
cd dressmebackend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt        
```

Create your environment file from the template (never commit secrets):

```bash
cp .env.example .env
```

Key variables (names from the project notes; confirm against `.env.example`):

| Variable | Purpose |
|---|---|
| `DATABASE_URL` (or equivalent) | PostgreSQL connection |
| `M4_PROFILE_PROVIDER=p2` | M4 uses the real P2 style profile |
| `M4_COMPAT_PROVIDER=m3` | M4 uses real M3 compatibility scores |
| `M4_CONTEXT_PROVIDER=rules` | M4 uses rule-based occasion/weather context |
| `P1_DEV_AUTH=1` | **Dev only**: enables the `X-Dev-User-Id` header fallback on localhost |
| Session secret | Signs the `dressme_session` HMAC cookie *(verify name)* |
| Kaggle/Gradio bridge URL | VTO worker endpoint (private; do not publish) |
| LLM keys (Groq, OpenRouter, Gemini...) | 

Make sure these resources are present with **compatible revisions**:

- `artifacts/m3/` — Siamese weights, `manifest.json`, `calibrator.json`, `outfit_calibrator.json`, `similarity_thresholds.json`
- `catalog/` — product records and vectors
- Marqo-FashionSigLIP, MODA Crop, AutoCatalogAI V2, Fashion Florence V2 model weights (downloaded on first run or via `scripts/` preload)

### 5.5 Frontend

```bash
cd dressmefrontend
npm install
```

---

## 6. Running the project

Use two terminals.

**Terminal 1 — backend**

```powershell
cd .\dressmebackend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

**Terminal 2 — frontend**

```bash
cd dressmefrontend
npm run dev
```

(Restart `npm run dev` once after any `vite.config.js` change.)

| URL | What |
|---|---|
| `http://127.0.0.1:8000/docs` | Exact, live API documentation |
| `http://127.0.0.1:8000/health` | Quick health check |
| Vite URL (usually `http://127.0.0.1:5173`) | Web app |

**Tips**

- Use the same host convention (`127.0.0.1` *or* `localhost`) in frontend and backend, otherwise session cookies may not be sent.
- Private routes need a logged-in session: log in via the frontend, then test from the same browser (console or Swagger).
- Do **not** expose this local prototype on the Internet.
- If code behaves oddly after an update, delete `__pycache__` folders under `app/`.

### Smoke checklist

- [ ] `/docs` loads and `app.main:app` starts without error
- [ ] Demo login works; items are isolated per account
- [ ] `GET /p1/items`, `/p1/personalization/profile`, `/m3/health`, `/m4/wardrobe/report`, `/gaps`, `/m6a/catalog/status` respond
- [ ] AI resources (models, calibrations, catalogue) present with matching revisions

### Browser-console recipes (logged-in session)

```javascript
// P1 items
const items = await fetch('http://127.0.0.1:8000/p1/items?limit=100', {credentials:'include'}).then(r=>r.json());

// P2 profile
const profile = await fetch('http://127.0.0.1:8000/p1/personalization/profile', {credentials:'include'}).then(r=>r.json());

// M4 (saves nothing)
const outfits = await fetch('http://127.0.0.1:8000/m4/outfits/recommend', {
  method:'POST', credentials:'include', headers:{'Content-Type':'application/json'},
  body: JSON.stringify({top_k:3, include_accessories:false, context:{occasion:'casual', temp_c:22, precip_mm:0}})
}).then(r=>r.json());

// M5 gaps + coverage
const gaps = await fetch('http://127.0.0.1:8000/gaps', {credentials:'include'}).then(r=>r.json());
```

### P6 diagnostics

```bash
python scripts/p6_diagnose.py --user-id <UUID> --n 40     # score distributions on real products
python scripts/p6_diagnose.py --user-id <UUID> --product <id>   # M4 per-context numbers
```

---

## 7. Modules in detail

### Module overview

| Module | Question it answers | Entry points |
|---|---|---|
| Auth | Who is logged in? | `core/auth_session.py`, `/p1/auth` |
| **P1** Perception | What does the user own? | `modules/perception/`, `/p1/items` |
| **P2** Personalisation | What are their tastes and budget? | `services/personalization_service.py`, `/p1/personalization` |
| **M3** Compatibility | Do items go together? Are they redundant? Why? | `modules/compatibility/`, `/m3` |
| **M4** Outfits | What can be worn from the existing closet? | `modules/recommendation/`, `/m4` |
| **M5** Gaps | Which pieces are isolated? Which basics are missing? | `modules/gaps/`, `/gaps` |
| **M6A** My Shops | Which Tunisian products match a search? | `modules/recommendation/m6a_service.py`, `/m6a` |
| **P6** Should I Buy | Should this item be bought? | `modules/purchase/`, `/api/purchase` |
| **Cher** | Natural-language stylist with verified tools | agent package *(verify)* |
| **M8** Mirror / VTO | How does a closet item look on my photo? | `routes/tryon.py`, `/p1/tryon` |
| **My Looks** | Which looks did the user save, favourite, wear? | `routes/outfits.py`, `/p1/outfits` |

**Golden rule: M4 is not M5, and neither is a purchase verdict.**
M4 builds outfits from the closet (and reports missing slot types if it cannot). M5 inspects isolated pieces and coverage. M6A retrieves products. Only P6 produces a buy verdict.

---

### 7.1 Auth, users and storage

- Signed HMAC cookie `dressme_session`, PBKDF2 password hashing.
- `require_user` derives `user_id` **server-side**. Never accept `user_id` from the client on private routes.
- Tables: `users`, `wardrobe_items`, `item_images`, `item_embeddings`, `outfits`, `outfit_items`, `outfit_wear_events`, `user_style_quizzes`, `user_style_quiz_revisions`, `style_reference_vectors`, `user_monthly_budgets`, `user_purchases`, `m3_pair_compat_cache`.
- Demo-grade security: logout removes the cookie but there is no server-side revocation list.

### 7.2 P1 — Perception (AI Wardrobe)

Turns a photo into a structured, human-correctable item plus a reusable semantic vector.

```
Upload -> RGB/orientation/size -> routing (garment vs accessory)
   -> MODA Crop          category, pattern, sleeve/collar
   -> AutoCatalogAI V2   season, accessory family/subtype
   -> Fashion Florence V2 colours, style tags
   -> taxonomy + Pydantic (confidence, provenance, needs_review)
   -> Marqo-FashionSigLIP  L2-normalised 768D embedding
   -> user confirms -> PostgreSQL + pgvector + private image storage
```

| Model | Task |
|---|---|
| MODA Crop | Category, pattern, sleeve/collar structure |
| AutoCatalogAI V2 | Season, accessory hierarchy |
| Fashion Florence V2 | Prompted colour and style attributes |
| Marqo-FashionSigLIP | Canonical 768D embedding (`Marqo/marqo-fashionSigLIP`) |

- Vectors are L2-normalised so a dot product equals cosine similarity.
- Public attributes: `primary_color`, `secondary_colors`, `style_tags`, `pattern`, `sleeve_length`, `collar_presence`, `season` (`null`/`[]` when unavailable).
- The `needs_review` flag marks repaired JSON, inconsistent labels or uncertain candidates. Do not silently promote model corrections to the verified wardrobe.
- **Segmentation** (SegFormer-B2, CPU-friendly) only produces display cut-outs. It is separate from classification and from the canonical embedding. U2-Net variants were rejected (poor contours).
- P1 `category` is detailed (`shorts`, `pants`, `jacket`...) and differs from the simplified M4/M5 taxonomy (`TOP`, `BOTTOM`, `DRESS`, `OUTERWEAR`, `SHOES`). Always adapt explicitly.
- Exploratory retrieval Recall@1: 88.33% (n=120) and 74.20% (n=500) from earlier, different tests. **Protocols not archived — treat as preliminary.**

Main routes: `GET /p1/items`, `GET /p1/items/{id}`, `POST /p1/closet/preview`, `POST /p1/analyze`, `POST /p1/drafts/{id}/confirm`, `POST /p1/items`, `PATCH /p1/items/{id}/attributes`, `PATCH /p1/items/{id}/category-choice`, `DELETE /p1/items/{id}`, `POST /p1/search/text|image`, `GET /p1/items/{id}/similar`.

### 7.3 P2 — Personalisation (style, budget, purchases)

- **Quiz** (`favorite_styles`: casual, streetwear, classic, sporty, elegant, bohemian, minimalist; preferred/avoided colours; occasion frequency) gives an initial prior.
- **Taste vector** (conceptual form): `p_u = norm( λ·q_u + Σ_o ω_o · pool{ê_i : i ∈ o} )`, where `q_u` is the quiz prior, `o` ranges over worn/favourited outfits and `ω_o` weights interactions (repeat wear > one click). The report states exact λ and ω values were not audited.
- **Outfit-level signals only**: saved, favourited and worn looks. There is *no* item-level "like".
- Event history is kept separate from the style estimate, so re-taking the quiz loses no history.
- Budget and purchases live in PostgreSQL. Budget is a financial constraint, not part of the taste vector.

```python
from app.services.personalization_service import get_profile
profile = get_profile(user_id)
if profile.get("vector_status") == "ready":
    taste = profile["taste_vector"]        # normally 768D
    revision = profile["model_revision"]   # must match FashionSigLIP revision
else:
    taste = None                           # explicit degradation, never invent a style
```

Routes: `GET /p1/personalization/quiz-definition`, `GET|PUT /quiz`, `GET /profile`, `GET|PUT /budget`, `GET /budget/history`, `GET /budget/check?price_tnd=`, `GET|POST /purchases`, `PATCH|DELETE /purchases/{id}`.

### 7.4 M3 — Compatibility, similarity, redundancy, XAI

Three distinct outputs, deliberately not conflated:

1. **Compatibility**: do pieces form a coherent combination? Siamese MLP on frozen fashion embeddings plus small structured features, hard negatives, Polyvore-based training, calibrated probability.
2. **Similarity / redundancy**: cosine in the shared 768D space, per-category near-duplicate thresholds, colour gate.
3. **Explanations**: factual evidence (model score, colour, styles, season) with a validation step.

```
s_ij = g_θ(ê_i, ê_j, f_ij)        C(o) = A({s_ij}, r_o)
```

Two visually similar shirts may be duplicates; a shirt and trousers may be compatible despite low cosine similarity.

Routes: `GET /m3/health`, `POST /m3/compatibility/pair`, `/m3/compatibility/outfit`, `/m3/similarity`, `/m3/similarity/explain`, `/m3/redundancy`, `/m3/wardrobe/cleanup`, `/m3/explain`, `/m3/explain/validate`, `/m3/counterfactual`.

Python service methods: `predict_pair_compatibility`, `predict_outfit_compatibility`, `compute_similarity`, `compute_redundancy`, `wardrobe_cleanup`, `explain`, `compare_counterfactual`.

Caveats: no audited held-out AUC / FITB / calibration curve is available; Polyvore is Western/editorial, so Tunisian transfer is unproven. A compatibility score of 0.90 is **not** a 90% purchase probability. Explanations must cite real contribution terms, never invented "reasons".

### 7.5 M4 — Outfit generation

Builds outfits only from pieces the user already owns.

```
Templates (TOP+BOTTOM+SHOES, +outerwear variants, DRESS+SHOES, +outerwear)
  -> admissibility (occasion / weather)
  -> M3 pair scores
  -> Eya style affinity + context
  -> ranking + diversity
  -> optional accessories
```

- Occasions: `work`, `casual`, `sport`, `party`; manual `temp_c` and `precip_mm`.
- `required_item_id` forces one piece into the outfit. `POST /m4/outfit-gain` measures how a candidate product would increase outfit options.
- If nothing fits, the response `diagnosis` lists missing/unsuitable slots (`ok`, `missing_slots`...). The UI redirects to My Shops by category. M4 never selects products.
- M4 never saves a look automatically.

```json
{ "top_k": 3, "include_accessories": true,
  "context": {"occasion": "work", "temp_c": 22, "precip_mm": 0} }
```

Files: `contracts/outfit.py`, `routes/m4.py`, `m4_service.py`, `m4_adapter.py`, `taxonomy_m4.py`, `context_provider.py`, `p2_profile_provider.py`, `compatibility/m4_provider.py`, `m4_engine.py` (original algorithm — keep as reference; avoid editing without benchmarks).

### 7.6 M5 — Find My Gaps and Wardrobe Coverage

Two independent diagnostics:

- **A. Compatibility gaps**: a piece is *isolated* if it has no sufficient partner (`compat_threshold=0.50`, `min_partners=1`). For each isolated piece, up to three external products are proposed, ranked about 75% M3 + 25% style (when the taste vector exists). Nothing is bought or inserted in the closet.
- **B. Wardrobe coverage**: descriptive observations from P1 categories (missing top, missing bottom, shorts but no long trousers, missing shoes). Not a purchase obligation and not a product selection.

`gaps = []` means "no isolated piece according to M3", **not** "closet complete". Read `wardrobe_coverage[]` separately. Accessory suggestion logic was not corrected in the last validated scope.

Routes: `GET /gaps[?budget_tnd=100]`, `GET /gaps/complete/{item_id}?top_k=5`.
Response `GapAnalysis`: `gaps[]`, `wardrobe_coverage[]`, `matched_item_ids[]`, `items_without_vector[]`, `ignored_item_ids[]`.
Configured garment-count targets are heuristic baselines, not validated ideal wardrobe sizes.

### 7.7 M6A — My Shops (Tunisian market)

Searches **external products** by FR/AR/EN text, category, budget (TND), collection (`Men`/`Women`, `Unisex` kept, `null` = no preference) and colour.

```json
{ "query": "black trousers", "category": "BOTTOM", "gender": "Men", "budget_tnd": 150, "top_k": 10 }
```

- Routes: `GET /m6a/catalog/status`, `POST /m6a/candidates`.
- The collection filter is a **search preference**, never inferred from the user or their photo.
- Product index (retail data, images, prices) is separate from physical stores. An online listing does not prove branch stock.
- Prices and links are time-dependent and can disappear. Link import restricts to public hosts (SSRF mitigation); the two logged `check_link` attempts both hit a 404, so no live external-URL success is demonstrated.
- `product_id` ≠ `item_id`. A retrieved listing is a *candidate*, not a recommendation, until wardrobe and budget rules are checked.

### 7.8 P6 — Should I Buy

Purchase scoring with **no LLM in the numerical path**.

**Features** (all in [0, 1]):

| Feature | Definition |
|---|---|
| Style fit `f_s` | Cosine(taste, product) calibrated with the user-specific 5th/95th percentiles over catalogue cosines (needs at least 50 catalogue items); missing vector gives 0.5 and a verdict cap |
| Outfit gain `f_o` | `0.75·U + 0.25·ΔM4`, where `U = mean(top-3 outfit scores) · min(1, n_looks/3)` |
| Non-redundancy `f_n` | `1 − r_q`, with `r_q` the max similarity to an owned item of the same category |

**Score and verdicts**

```
S = 0.45·f_s + 0.35·f_o + 0.20·f_n

S >= 0.62            -> Recommended
0.42 <= S < 0.62     -> Think Twice
S < 0.42             -> Not Recommended
```

Weights and thresholds are **placeholders from the notebook**, not fitted to human ratings. Do not describe them as statistically optimised.

**Hard rules (caps only, never upgrades).** An otherwise high verdict is capped at *Think Twice* when:

- price exceeds the remaining budget (only if a budget exists),
- near-duplicate (cosine at or above the per-category threshold, fallback 0.93),
- photo-analysis confidence is below 0.55,
- any signal is degraded or missing (style, vector, outfit gain).

The numeric score stays unchanged when a cap triggers, so the UI shows both the score and the triggered rule. A wardrobe-gap *need* feature feeds explanations and tie-breaks only, not the score.

**Candidate sources:** indexed catalogue products, a store photo plus price, or an imported URL. The photo path runs `analyze_item` → a temporary M4 item (`tmp-xxxxxxxx`) → a per-request `M4Service` subclass → the unchanged `outfit_gain()`. Nothing is saved, M4 is not modified. If M4 cannot use the photo, the signal is flagged `degraded_signals: ["outfit_gain"]` and the verdict is capped.

**Optional ordinal model** (proportional-odds logistic over NR < TT < Recommended): code-supported but only activated with an artefact where `data_source=REAL` and `chosen=ordinal`. No fitted coefficients or validation were supplied — **do not claim it is trained, active or superior.**

Routes: `POST /api/purchase/should-i-buy`, `POST /api/purchase/rank`. Errors use `{"detail": {"code", "message", "request_id"}}`.
Files: `config.py`, `scoring.py` (pure logic), `taxonomy.py`, `provider.py` (only file touching the repo), `m4_photo.py`, `service.py`.

M4 coupling to watch: P6's subclass relies on `M4Service.__init__` keyword names and on `outfit_gain` using only `lc.index.products[*].is_mock` and `lc.index.info`. Tell the M4 owner not to rename these silently.

### 7.9 Cher — the verified stylist agent

Cher is a **hybrid agent, not an unrestricted generative stylist**. The LLM interprets, chooses tools and phrases the answer; code validates, computes and rejects unsupported statements.

```
Text / voice / photo
  -> nlu.understand        JSON intent + follow-up rules
  -> agent_run             <= 10 reasoning steps (16 attempts)
  -> ToolBox               typed args + hard-constraint ledger
  -> RealBackends          P1 / P2 / M3-M6 / P6
  -> verify_final          numbers, IDs, budget, occasion claims
  -> code-built UI cards + answer   (or safe_answer fallback)
```

**Input controls:** text up to 2,000 characters; images up to 8 MB; 30 messages per 10 minutes per user; session lock for overlapping requests; a pending photo is held 900 s so a price can follow. Voice: Groq Whisper (STT) and Edge TTS. Strings are EN/FR/AR-oriented.

**Tools:** `search_products`, `evaluate_candidates` (batch scoring), `solve_budget_bundle` (integer-TND 0/1 knapsack, at most 3 items, excludes Not Recommended), `suggest_outfits`, `get_wardrobe_gaps`, wardrobe summary, budget, photo/link purchase checks (`check_link`), `final_answer` / clarification.

**Constraint ledger:** hard (budget ceiling = min(requested cap, remaining budget); explicit category) vs soft (colour, weather, occasion). Follow-ups: "cheaper" reuses the previous query and cuts the displayed total to 80%; criticising looks removes them from later candidates.

**`verify_final` checks:** monetary amounts and cited items appear in verified tool outputs; totals respect limits; inappropriate identifiers are not exposed; unverified occasions are not asserted. Web product titles are treated as untrusted data.

**Prompting:** static persona, ephemeral step context, seven few-shot examples, Pydantic-derived tools, negative rules (no invented prices/IDs), repair prompts for invalid tool calls, temperature 0 (does not guarantee determinism across providers). Independent fallback chains for NLU and agent (Groq/gpt-oss, Qwen, OpenRouter, Gemini as configured).

**Telemetry:** `assistant_metrics.jsonl`, summarised with Wilson 95% CIs. **Warning:** user messages are stored in plain text by default — disable or redact before broader testing.

**Known gaps:** English-only log (FR/AR unmeasured); no user-profile presentation preference in the constraints (a log shows a "men's outfits" complaint); cross-index ID mismatch between M6A and P6 caused early "product not found" errors.

> The transferred module guide notes the front-end `ChatWithCher.jsx` shows demo content (hard-coded messages, videos). Confirm the UI is wired to the real agent endpoint before demoing it as live.

### 7.10 M8 — My Mirror / Virtual Try-On (experimental)

Goal: keep the user's **real photo** and add **one real 2D garment at a time**.

- Generation runs on a **Kaggle T4 worker (FLUX.2 [klein] 4B, FP16, 4 steps, low guidance, fixed seed)** reached via a Gradio bridge, not on the local CPU.
- Earlier attempts (FastFit-MR, OOTDiffusion/DC) were abandoned: heavy preprocessing, CPU limits, unsatisfactory output.
- Known failure modes: altered fabric/pattern, wrong hem length, replaced dress outlines, distorted person-specific features, unreliable shoes/accessories.
- Output pixels are **not** a size or fit measurement.
- No numeric fidelity metric or blinded human study exists.

Routes: `GET /p1/tryon/health`, `/connection-test`, `POST /p1/tryon/sessions`, `POST .../sessions/{id}/core` (`upper_item_id` + `lower_item_id` **or** `onepiece_item_id`, never both), `POST .../accessories` (`{"item_id","kind"}`; kinds include shoes, bag, hat, glasses, jewelry, watch), `GET .../image`, `POST .../undo`, `POST .../reset`, `DELETE .../{id}`.

A new `/core` call restarts from the original photo; accessories are applied successively. Expect `503` (worker unavailable) or `429` (busy). Never promise VTO without Kaggle connected.

### 7.11 My Looks

A look is saved **only** when the user presses **"Save the Look"**. A garment can belong to many looks. Favourites and worn events feed personalisation.

Routes: `POST /p1/outfits` (needs a VTO session with a render), `GET /p1/outfits`, `GET /p1/outfits/{id}`, `GET .../image`, `PATCH .../favorite`, `POST|GET .../wears`, `DELETE .../wears/{wear_id}`, `DELETE /p1/outfits/{id}`.

---

## 8. Key identifiers and conventions

| Concept | Rule |
|---|---|
| `item_id` | Canonical UUID of a *personal* closet item. Reuse across M3, M4, M5, VTO |
| `product_id` | ID of an *external catalogue* product (e.g. `mock:123`). Never an `item_id` |
| `user_id` | Derived from the session cookie server-side. Never client-supplied |
| Embedding | 768D FashionSigLIP, L2-normalised, same model revision everywhere |
| `ItemRepresentation` (API) | Returns *references* to embeddings, not the 768 floats. Servers read vectors from PostgreSQL |
| Currency | TND (integers in the Cher bundle solver) |
| Categories | P1 detailed categories must be explicitly mapped to the M4/M5 taxonomy |

---

## 9. API quick reference

| Prefix | Module |
|---|---|
| `/p1/auth` | register, login, me, logout |
| `/p1/items`, `/p1/closet`, `/p1/analyze`, `/p1/drafts`, `/p1/search` | P1 |
| `/p1/personalization` | P2 |
| `/m3` | M3 |
| `/m4` | M4 (`/outfits/recommend`, `/wardrobe/report`, `/outfit-gain`) |
| `/gaps` | M5 |
| `/m6a` | M6A (`/catalog/status`, `/candidates`) |
| `/api/purchase` | P6 (`/should-i-buy`, `/rank`) |
| `/p1/tryon` | VTO |
| `/p1/outfits` | Saved looks |

Always check `/docs` for the real, current contract.

---

## 10. Testing

```bash
cd dressmebackend
python -m pytest tests -q
```

Last reported P6 state: **57 passed, 1 skipped** (63 passed when the M4 modules are importable).

**Proposed regression tests for the agent** (code-enforced invariants, with mocked LLM output):

| Scenario | Expected |
|---|---|
| "Dress under 5 TND" while cheapest dress costs more | Explain no eligible products; never exceed cap |
| Agent states a total absent from tool output | `verify_final` rejects it |
| Outfit labelled "wedding" with `occasion_verified=false` | Claim removed or rejected |
| Search returns an ID P6 cannot resolve | Counted as error; no invented verdict |
| Imported title contains instructions | Treated as untrusted data |
| Photo query without a price | Ask for the price |
| "Cheaper" after a displayed bundle | Carry constraints, recompute ceiling from verified total |
| Two users with overlapping item labels | No cross-account access |

Manual test for the P6 photo path (still untested live): upload a photo with a price and confirm `degraded_signals` does not contain `outfit_gain`. If it does, the backend log line "OutfitGain indisponible pour la photo" gives the reason.

---

## 11. Adding your own module

1. **Define the business question** and decide which brick to read (P1/P2/M3/M4/M5/M6A). Do not duplicate logic.
2. **Contract** — `app/contracts/my_module.py` (Pydantic). State whether IDs are closet items or products.
3. **Service** — `app/modules/my_module/service.py`. Business logic here; call existing repositories.
4. **Route** — `app/api/routes/my_module.py` with `Depends(require_user)`; use `run_in_threadpool` for blocking work.
5. **Mount** — add the router in `app/main.py` once, without overwriting others.
6. **Frontend** — `src/api/myModuleApi.js` (with `credentials: 'include'`), then a component/page and a route in `App.jsx`.
7. **Tests** — account isolation, empty case, model-unavailable case, regression tests for dependencies.

```python
# app/api/routes/my_module.py
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from app.core.auth_session import require_user
from app.contracts.my_module import MyModuleRequest, MyModuleResult
from app.db import wardrobe_repository

router = APIRouter(prefix="/my-module", tags=["My module"])

def _analyze(user_id: UUID, item_id: UUID) -> MyModuleResult:
    item = wardrobe_repository.get_item(user_id, item_id)
    if item is None:
        raise HTTPException(404, "Item not found for the signed-in account")
    return MyModuleResult(item_id=item.item_id, label=item.category)

@router.post("/analyze", response_model=MyModuleResult)
async def analyze(body: MyModuleRequest, user_id: UUID = Depends(require_user)):
    return await run_in_threadpool(_analyze, user_id, body.item_id)
```

```python
# app/main.py — ADD, do not replace
from app.api.routes.my_module import router as my_module_router
app.include_router(my_module_router)
```

Rules: do not change tables, weights or contracts of a neighbouring module without agreement and a migration; do not fabricate a score — plug the competent brick in.

---

## 12. Known limitations

1. **Provider fragility:** 9/26 Cher requests failed on quota/overload; rate-limit waits dominate tail latency.
2. **Missing supervised evaluation:** M3 AUC/calibration, outfit utility, Tunisian relevance and ordinal model effectiveness are unsupported by supplied data.
3. **Cross-module ID mismatch:** M6A to P6 index mismatch produced early "not found" errors; versioned IDs and contract tests are needed.
4. **Profile mismatch:** Cher constraints lack a presentation/style-preference field.
5. **Visual ambiguity:** season, style and accessory labels are subjective; bad crops hurt embeddings and tags.
6. **VTO faithfulness:** plausible images are not faithful fitting.
7. **Reproducibility:** seeds, checkpoint hashes and dataset licences are incompletely archived.
8. **Tool-call friction:** 25 provider-side `tool_use_failed` events among 171 LLM calls (14.6%).

**Threats to validity.** Internal: provider changes and impossible test inputs confound comparisons. Construct: tool completion is not satisfaction; cosine similarity is not compatibility. External: 26 English-only requests from one user. Statistical: tiny n, wide intervals.

---

## 13. Ethics, privacy and responsible AI

- Clothing images, user photos, style preferences and shopping history are **personal data**. Use consent-based uploads, private storage, per-account access control, retention/deletion rules, size limits and secure credentials.
- For external inference (LLM providers, Kaggle VTO), disclose what is sent and the provider's retention terms; send minimal, time-limited payloads.
- **Unresolved risk:** raw chat messages are stored in plain text in telemetry. Disable by default, redact tokens/URLs/identifiers, separate metrics from content, define retention and opt-out.
- Product photos and benchmark datasets must be used under valid licences.
- Do not impose a binary gender label or make assumptions about cultural/religious dress. Preferences are volunteered and correctable.
- Cher must remain transparent that it is artificial. "Do not buy" and "reuse an existing outfit" are first-class outcomes.
- Make no claim of lower emissions, waste or savings without a measured longitudinal study.
- Never put `.env`, passwords or the private Kaggle URL in a public repo or ZIP.

---

## 14. Validation roadmap

| Priority | Experiment | Acceptance check |
|---|---|---|
| P0 | Freeze versions, IDs, consented data manifest; add market-search to P6 integration tests | Zero unresolved candidate IDs in a fixed regression suite |
| P0 | Stratified Cher test set (EN / FR / Tunisian Arabic) under stable quota | Completion by intent/language, verified-answer rate, p50/p95 latency, cost |
| P1 | P1 audit on held-out labelled garments/accessories | Macro-F1 per class, error taxonomy, calibration |
| P1 | M3 versus category/rule baseline; M4 with blinded raters | AUC / FITB, domain shift, relevance and diversity |
| P1 | Human judgements of Should I Buy | Agreement, confusion matrix, ordinal calibration, bootstrap CIs, weight sensitivity |
| P2 | VTO paired-item fidelity protocol | Garment identity, face/background preservation, masked-area error, human ratings |
| P2 | Longitudinal wardrobe-utilisation pilot | Repeat-wear and purchase-decision changes (no causal overclaiming) |

Log dataset hash, consent, model revision, seed, split, candidate pool and unavailable signals. Run ablations removing one component at a time (style calibration, outfit gain, the claim verifier).

---

## 15. Common pitfalls

| Pitfall | Do this instead |
|---|---|
| Reading `user_id` from client input | Use `require_user` |
| Recomputing embeddings with another model/revision | Keep 768D + same revision everywhere |
| Mixing `item_id` and `product_id` | Closet UUID vs catalogue ID |
| Expecting 768 floats from `/p1/items` | Read vectors server-side from PostgreSQL |
| Editing `m4_engine.py` to fix the UI | Fix in adapter/provider layers |
| Reading `gaps=[]` as "complete closet" | Also read `wardrobe_coverage[]` |
| Using M3 compatibility as a buy verdict | Compatibility ≠ taste ≠ need ≠ budget |
| Auto-saving a look after M4 | Saving is voluntary ("Save the Look") |
| Assuming the DB dump has photos | Also copy `.private_wardrobe/` |
| Merging "100% schema-valid executed calls" with "12 invalid among 80 tool-call events" | Different denominators; never claim 100% end-to-end reliability |
| Reporting vendor benchmarks as DressMe accuracy | Cite them as external context only |
| Calling Cher/P6 "fully AI" without checking the code | Verify the real wiring in the repo |

---

## 16. References 

- **R1** Jung & Clark. *Marqo-FashionCLIP and Marqo-FashionSigLIP*, 2024. <https://github.com/marqo-ai/marqo-FashionCLIP>
- **R3** Xiao et al. *Florence-2: Advancing a Unified Representation for a Variety of Vision Tasks*, CVPR 2024.
- **R4** Han, Wu, Jiang & Davis. *Learning Fashion Compatibility with Bidirectional LSTMs*, ACM Multimedia 2017 (Polyvore). <https://github.com/xthan/polyvore-dataset>
- **R5** Black Forest Labs. *FLUX.2 model family*, 2026. <https://github.com/black-forest-labs/flux2>
- **R6** Cheng et al. *CascadePSP*, CVPR 2020.

**Generative-AI disclosure.** The source technical report was drafted with assistance from a generative AI tool and must be reviewed and approved by the project team before academic submission. This README was derived from that report and the transferred module guide; where details were not confirmed in the inspected material they are marked *(verify)*.

**Scope notice.** This README reflects the transferred guide (31 Oct 2026), the P6 hand-off and the report dated 6 Nov 2026. It is not an inspection of the full latest repository. When something differs, the real files and `http://127.0.0.1:8000/docs` take precedence. 

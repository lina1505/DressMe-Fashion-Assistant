# DressMe — AI Fashion Assistant for the Wardrobe You Already Own


🎥 **Demo:** [watch on LinkedIn](https://lnkd.in/p/eDDpnnJb)

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-Vite-61DAFB?logo=react&logoColor=black)
![PyTorch](https://img.shields.io/badge/PyTorch-EE4C2C?logo=pytorch&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-pgvector-4169E1?logo=postgresql&logoColor=white)

> **Team project** · Advanced Data Science · ESPRIT · 2026 · team of 6
> Research prototype — not production-ready.

DressMe helps users **make the most of the clothes they already own before buying anything new**. It combines computer vision, vector retrieval, learned outfit compatibility, personalisation, a rule-constrained purchase score, a guarded LLM stylist agent (**Cher**) and an experimental virtual try-on.

**Design principle:** the LLM never owns numbers, budgets, IDs or facts. It plans and phrases; deterministic code computes and verifies.

---

## ✨ Features

| Feature | What it does |
|---|---|
| **AI Closet** | Photo → category, colours, pattern, season + a 768-D embedding, stored per user |
| **Outfit generation** | Builds outfits only from items the user owns, by occasion and weather |
| **Compatibility & similarity** | Scores how well pieces go together, detects duplicates, explains why |
| **Find My Gaps** | Finds isolated pieces and suggests compatible products from a Tunisian catalogue |
| **Should I Buy?** | Transparent purchase score (style fit, outfit gain, non-redundancy) with hard budget rules |
| **Cher** | Natural-language stylist agent (text, voice, photo) that only states verified facts |
| **My Mirror** | Experimental virtual try-on (FLUX.2 Klein 4B on a Kaggle T4 GPU) |

---

## 👩‍💻 My contribution — M3: Compatibility, Similarity & Explainability

I designed, trained and integrated the **M3 module**, which the outfit generator, gap detection and purchase scoring all build on.

**Compatibility model**
- Data pipeline on **Polyvore** (disjoint split): audit, normalisation, embedding extraction with **Marqo-FashionSigLIP** (768-D).
- **Siamese MLP** on frozen fashion embeddings plus small structured features, then probability **calibration**.
- Compared against baselines on the test set (outfit level):

| Model | Compatibility AUC | FITB (4 candidates) |
|---|---|---|
| Random | 0.50 | 0.25 |
| Cosine similarity | 0.763 | 0.541 |
| **Siamese MLP (mine)** | **0.928** | **0.684** |

- Calibration: ECE 0.028 (outfit) / 0.022 (pair).

**Similarity, redundancy & explainability**
- Cosine similarity in the shared embedding space, with **per-category near-duplicate thresholds** and a colour gate, kept deliberately separate from learned compatibility.
- **Evidence-based explanations** (model score, colour, style, season) with a validation step, plus **counterfactual** comparisons. Explanations never invent reasons.

**Engineering & integration**
- Exported the trained model and wrote **parity tests against the real weights (54 tests passing)**.
- Exposed the module through FastAPI (`/m3/compatibility`, `/m3/similarity`, `/m3/redundancy`, `/m3/explain`, `/m3/counterfactual`…) with Pydantic contracts.
- Integrated a teammate's Tunisian product catalogue with M3 to redefine gap detection: *a gap is a piece with no compatible partner in the wardrobe, resolved by proposing a compatible catalogue product.*

**Limitations (honest)**: Polyvore is Western/editorial, so transfer to Tunisian wardrobes is unproven. Further sanity checks (shuffled-label control, multiple seeds) are still in progress. A compatibility score is not a purchase probability.

---

## 🏗️ Architecture

```
React / Vite  (Closet | Looks | Mirror | Shop | Cher | Should I Buy)
        │  session cookie
        ▼
FastAPI gateway  (auth, user scope, Pydantic contracts)
  ├── /p1/items            Perception: 4 pretrained vision models + FashionSigLIP embeddings
  ├── /p1/personalization  Style quiz, taste vector, budget
  ├── /m3                  Compatibility, similarity, XAI          ← my module
  ├── /m4                  Outfit generation (uses M3 scores)
  ├── /gaps                Gap detection + wardrobe coverage (uses M3)
  ├── /m6a                 Tunisian product catalogue search
  ├── /api/purchase        Should I Buy (uses M3 + M4)
  └── /p1/tryon            Virtual try-on (Kaggle T4 bridge)
        │
        ├── PostgreSQL 16 + pgvector   (users, items, 768-D vectors, looks)
        └── Kaggle T4 worker via Gradio (try-on only)
```

---

## 🛠️ Tech stack

**AI / ML:** PyTorch, Marqo-FashionSigLIP, Florence-2, SegFormer, FLUX.2 Klein, Siamese networks, calibration
**LLM agent:** tool calling, Pydantic-typed tools, output verification, fallback chains (Groq, OpenRouter, Gemini)
**Backend:** Python, FastAPI, PostgreSQL 16 + pgvector, Docker
**Frontend:** React, Vite

---

## 🚀 Quick start

```bash
# Database
cd dressmebackend
docker compose -f infra/compose.p1.yml up -d

# Backend
python -m venv .venv && source .venv/bin/activate   # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env        # fill in your own values, never commit .env
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Frontend (second terminal)
cd dressmefrontend
npm install
npm run dev
```

API docs: `http://127.0.0.1:8000/docs`

📘 **Full technical guide** (every module, API routes, scoring formulas, testing, ethics): [`docs/TECHNICAL_GUIDE.md`](docs/TECHNICAL_GUIDE.md)

---

## 👥 Team & credits

Built by a team of 6 students at ESPRIT, each owning one module:
- **Lina Ben Abdallah** — Compatibility, Similarity & Explainability; integration with gap detection
- **Malak Zaalouni** — AI-Powered Clothing Perception and Virtual Try-On
- **Eya Lajimi** — User Modeling & Personalization + Budget
- **Asma Gueza** — Tunisian Market + Wardrobe Gap Detection
- **Rania Belhassine** — Personalized Outfit Recommendation & Product Retrieval
- **Eya Latiri** — Should I Buy & Agent

Datasets and models are used under their respective licences (Polyvore, Marqo-FashionSigLIP, Florence-2, FLUX.2). Polyvore images are not redistributed in this repository.


"""M0 - normalize_product / validate_product : prix en TND, categorie devinee, rejet motive."""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd

from app.contracts.catalog_product import Product
from app.modules.market.config import KEYWORDS, PADDED_OUTERWEAR, SKIRT_WORDS, SLEEVELESS_TOP, STOP

JEWELRY = re.compile(r"^(bracelet|boucle)[a-z]?$")


# ---------- mapping des categories ----------
def _words(text) -> list[str]:
    t = unicodedata.normalize("NFD", str(text).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"short[\s-]*sleeves?", " ", t)
    t = re.sub(r"pantalons?\s+culottes?", " pantalon ", t)
    return re.findall(r"[a-z]+", t)


def _tokens(text) -> set[str]:
    w = _words(text)
    out = set(w)
    out |= {x[:-1] for x in w if x.endswith("s") and len(x) > 3}
    out |= {x[:-2] for x in w if x.endswith("es") and len(x) > 4}
    out |= {a + b for a, b in zip(w, w[1:])}
    return out


def refine_outerwear(toks: set[str]) -> str:
    """« Veste » trouvée par mot-clé : haut sans manches ou jupe mal classés ? (voir config.SLEEVELESS_TOP)."""
    if toks & SKIRT_WORDS:
        return "bottom"
    if toks & SLEEVELESS_TOP and not toks & PADDED_OUTERWEAR:
        return "top"
    return "outerwear"


def map_from_title(title) -> str | None:
    if JEWELRY.match("".join(_words(title))):
        return "accessory"
    toks = _tokens(title)
    for cat, words in KEYWORDS:
        if toks & words:
            return refine_outerwear(toks) if cat == "outerwear" else cat
    return None


def map_from_site(raw_categories) -> str | None:
    """Chaque rayon est lu séparément ; s'ils donnent des types différents : ambigu."""
    found: set[str] = set()
    for c in raw_categories or []:
        toks = _tokens(c)
        for cat, words in KEYWORDS:
            if toks & words:
                found.add(cat)
                break
    return found.pop() if len(found) == 1 else None


# ---------- normalisation ----------
def _clean(v):
    if v is None or v is pd.NA:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    return v


def normalize_product(d: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    title = (_clean(d["title"]) or "").strip()
    raw_price = _clean(d["price_raw"])
    price = raw_price / 10 ** int(d["price_minor_unit"]) if raw_price is not None else None
    url = _clean(d["url"])

    if d["product_type"] == "woosb":
        cat, via = "bundle", "product_type"
    else:
        cat = map_from_title(title)
        via = "title" if cat else None
        if cat is None:
            cat = map_from_site(d["raw_categories"])
            via = "site_category" if cat else None

    avail = _clean(d["available"])
    return {
        "id": hashlib.md5(f"{d['source']}{url}".encode()).hexdigest(),
        "source": d["source"],
        "title": title,
        "brand": _clean(d["brand"]),
        "price_tnd": price,
        "url": url,
        "image_url": _clean(d["image_url"]),
        "category": cat,
        "category_via": via,
        "availability": bool(avail) if avail is not None else None,
        "last_seen": now,
        "is_stale": False,
    }


def inherit_annou(df: pd.DataFrame) -> pd.DataFrame:
    """Variantes de couleur d'Annou : héritent du produit de base."""
    sub = df[df["source"] == "annou"]
    ref = [
        (set(_words(t)) - STOP, c)
        for t, c in zip(sub["title"], sub["category"])
        if isinstance(c, str) and c not in ("bundle", "exclude")
    ]
    for i, r in sub[sub["category"].isna()].iterrows():
        w = set(_words(r["title"])) - STOP
        best = None
        for rw, c in ref:
            if rw and rw <= w and (best is None or len(rw) > len(best[0])):
                best = (rw, c)
        if best:
            df.at[i, "category"] = best[1]
            df.at[i, "category_via"] = "inherited"
    return df


def validate_product(r) -> str:
    """Renvoie 'OK' ou la première raison de rejet."""
    p = r["price_tnd"]
    if p is None or pd.isna(p) or p <= 0:
        return "prix invalide"
    if not r["url"] or not str(r["url"]).startswith("http"):
        return "url invalide"
    if r["category"] == "bundle":
        return "lot (bundle)"
    if r["category"] == "exclude":
        return "hors périmètre"
    if pd.isna(r["category"]):
        return "catégorie non mappée"
    if not r["image_url"] or pd.isna(r["image_url"]):
        return "pas d'image"
    return "OK"


def _py(v):
    """Convertit récursivement les valeurs NumPy/Pandas en types Python natifs."""
    if v is None or v is pd.NA:
        return None

    if isinstance(v, dict):
        return {k: _py(val) for k, val in v.items()}

    if isinstance(v, (list, tuple)):
        return [_py(val) for val in v]

    if hasattr(v, "tolist"):
        return _py(v.tolist())

    return _clean(v)


def to_product(r: dict) -> Product:
    r = {k: _py(v) for k, v in r.items()}
    r = {k: _clean(v) for k, v in r.items()}
    return Product(**{k: r[k] for k in Product.model_fields if k in r})


@dataclass
class CatalogBuild:
    all: pd.DataFrame
    valid: pd.DataFrame
    rejected: pd.DataFrame
    n_duplicates: int
    n_contract_refused: int


def build_catalog(
    extracted: dict[str, list[dict]],
    now: datetime | None = None,
) -> CatalogBuild:
    """extracted = lignes issues de extract_all(). Remplace rebuild() du notebook."""
    now = now or datetime.now(timezone.utc)
    rows = [
        normalize_product(r, now)
        for source_rows in extracted.values()
        for r in source_rows
    ]
    d = pd.DataFrame(rows)
    if d.empty:
        return CatalogBuild(d, d.copy(), d.copy(), 0, 0)

    n_dup = int(d.duplicated("id").sum())
    d = d.drop_duplicates("id").reset_index(drop=True)
    d = inherit_annou(d)
    from app.modules.market.catalog_store import load_category_overrides
    for pid, cat in load_category_overrides().items():          # corrections manuelles (category_overrides.csv)
        d.loc[d["id"] == pid, ["category", "category_via"]] = [cat, "manual"]
    d["reason"] = d.apply(validate_product, axis=1)

    ok_idx = []
    for idx in d.index[d["reason"] == "OK"]:
        try:
            to_product(d.loc[idx].to_dict())
            ok_idx.append(idx)
        except Exception:  # noqa: BLE001
            d.loc[idx, "reason"] = "refusé par le contrat"

    refused = int((d["reason"] == "refusé par le contrat").sum())
    valid = d.loc[ok_idx].copy()
    rejected = d[d["reason"] != "OK"].copy()

    return CatalogBuild(d, valid, rejected, n_dup, refused)


def to_catalog_frame(valid: pd.DataFrame) -> pd.DataFrame:
    """Produits valides -> DataFrame au format du contrat Product."""
    prods = [to_product(r) for r in valid.to_dict("records")]
    return pd.DataFrame([p.model_dump() for p in prods])

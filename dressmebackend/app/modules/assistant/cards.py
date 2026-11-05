"""Cartes et pastilles de suggestion, construites par le code à partir de l'état des outils (`ChatResponse.data["ui"]`)."""
from __future__ import annotations

from typing import Optional

OCC_TITLE = {"wedding": "Wedding look", "work": "Work look", "party": "Party look", "sport": "Sport look", "casual": "Casual look"}


def _product(p: dict) -> dict:
    return {"product_id": p["product_id"], "title": p["title"], "brand": p.get("brand", ""), "price_tnd": p["price_tnd"],
            "category": p["category"], "image_url": p.get("image_url", "") or "", "url": p.get("url", "") or "",
            "verdict": p.get("verdict", "Think Twice"), "score_pct": p.get("score_pct", 0), "reasons": (p.get("reasons") or [])[:2],
            "degraded_signals": p.get("degraded_signals", [])}


def build_cards(ui: dict, intent_name: str, occasion: Optional[str]) -> list[dict]:
    cards: list[dict] = []
    for i, o in enumerate(ui.get("outfits", []), 1):
        closet_ids = [p["item_id"] for p in o["pieces"] if p["source"] == "closet" and p.get("item_id")]
        verified = o.get("occasion_verified")
        title = (OCC_TITLE.get(o.get("occasion") or occasion) if (o.get("occasion") or occasion) and verified else None) or f"Look {i}"
        cards.append({"type": "outfit", "outfit_id": o["outfit_id"], "title": title, "score_pct": o["score_pct"],
                      "pieces": [{**p, "image_url": p.get("image_url", "") or ""} for p in o["pieces"]],
                      "uses_new_piece": bool(o.get("uses_product")), "mirror_item_ids": closet_ids, "context": ui.get("context") or {},
                      "occasion": o.get("occasion"), "occasion_verified": o.get("occasion_verified")})
    for p in ui.get("products", []):
        if p["path"] == "catalog" and intent_name != "should_buy":
            cards.append({"type": "product", **_product(p)})
        else:
            cards.append({"type": "verdict", "source": p["path"], "product_id": p["product_id"] if p["path"] == "catalog" else None,
                          "title": p["title"], "price_tnd": p["price_tnd"], "image_url": p.get("image_url", "") or "", "url": p.get("url", "") or "",
                          "price_note": p.get("price_note"), "verdict": p["verdict"], "score_pct": p["score_pct"], "reasons": p["reasons"][:4],
                          "rules_triggered": p["rules_triggered"], "degraded_signals": p["degraded_signals"], "features": p["features"]})
    g = ui.get("gaps")
    if g:
        cards.append({"type": "gaps", "isolated": g["isolated"], "coverage": g["coverage"], "suggested_categories": g["suggested_categories"],
                      "missing_for_occasion": g["missing_for_occasion"],
                      "suggestions": [_product({"verdict": "Think Twice", "score_pct": 0, "category": "", **s, "product_id": s.get("product_id") or s["id"]})
                                      for s in g["suggestions"]]})
    b = ui.get("bundle")
    if b and b["items"]:
        cards.append({"type": "bundle", "items": [_product(p) for p in b["items"]], "total_tnd": b["total_tnd"], "max_budget": b["max_budget"]})
    return cards


_CHIPS = {
    "en": {"outfits": ["Something more casual", "Show me 3 outfits", "What am I missing?"], "products": ["Cheaper options", "What about shoes?", "Show me 2 outfits"],
           "verdict": ["Find something similar", "What am I missing?"], "gaps": ["Find me a top", "Find me shoes"], "default": ["Outfit for work", "What am I missing?", "Find me a dress under 150 TND"]},
    "fr": {"outfits": ["Plus décontracté", "Montre-moi 3 tenues", "Qu'est-ce qui me manque ?"], "products": ["Moins cher", "Et les chaussures ?", "Montre-moi 2 tenues"],
           "verdict": ["Trouve quelque chose de similaire", "Qu'est-ce qui me manque ?"], "gaps": ["Cherche-moi un haut", "Cherche-moi des chaussures"], "default": ["Une tenue pour le travail", "Qu'est-ce qui me manque ?", "Une robe à moins de 150 TND"]},
    "ar": {"outfits": ["أكثر عادي", "ورّيني 3 لبسات", "شنوة ناقصني؟"], "products": ["أرخص", "وما بالك بالصباط؟", "ورّيني 2 لبسات"],
           "verdict": ["لوّجلي على شي مشابه", "شنوة ناقصني؟"], "gaps": ["لوّجلي على قميص", "لوّجلي على سباط"], "default": ["لبسة للخدمة", "شنوة ناقصني؟", "فستان أقل من 150 دينار"]},
}


def suggestions_for(route: str, cards: list[dict], lang: str) -> list[str]:
    """Pastilles de relance proposées par le CODE (des phrases que `nlu.inherit` sait reprendre, sans référent caché)."""
    if route == "agent_ask":
        return []
    chips = _CHIPS.get(lang, _CHIPS["en"])
    kinds = {c["type"] for c in cards}
    key = ("outfits" if "outfit" in kinds else "verdict" if "verdict" in kinds else "products" if kinds & {"product", "bundle"}
           else "gaps" if "gaps" in kinds else "default")
    return chips[key][:3]

"""Moteur M4 : candidats -> pruning -> score -> Top-K -> accessoires -> diagnostic.

Portage LIGNE À LIGNE des cellules §5, §5a et du wrapper accessoires du notebook v6.
Seul changement : l'état global (COL, SLOT, EMB, _PAIR_CACHE, NORM, CFG, COMPAT_FN, règles de contexte)
est remplacé par des attributs d'un objet ``M4Engine`` construit pour UNE requête :

    notebook                      ici
    COL[i], SLOT[i], EMB, CATID   self.cat.col[i], self.cat.slot[i], self.cat.emb, self.cat.catid
    compat(i, j) / _PAIR_CACHE    self.compat(i, j) / self.cat.pair_cache (lié à la version, D9)
    COMPAT_FN                     self.compat_provider.score_pairs        (port compatibilité : M3, P2)
    item_allowed / ctx_item       self.rules.item_allowed / item_context_score (port P2)
    is_rainy                      self.rules.is_rainy
    NORM, CFG                     self.norm, self.cfg (copies ; seuils = calibration de la version)
    u = dict(...)                 UserState (mêmes champs)

Les algorithmes, l'ordre des boucles, les tris et les arrondis sont inchangés : la parité est vérifiée
par tests/test_m4_parity.py contre le code du notebook exécuté sur la garde-robe P1.
"""
from __future__ import annotations

import itertools
import math
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

import numpy as np

from app.modules.recommendation import config_m4 as conf
from app.modules.recommendation.catalog import Catalog, CatalogError
from app.modules.recommendation.ports import CompatibilityProvider, Context, ContextRules
from app.modules.recommendation.taxonomy_m4 import ACCESSORY_SLOTS, CORE_SLOTS

VARIANTS = ("compat_only", "+personalization", "+context")


class CompatContractError(RuntimeError):
    """Le fournisseur de compatibilité a renvoyé une valeur hors contrat."""
    code = "COMPAT_CONTRACT_VIOLATION"


@dataclass
class UserState:
    """Équivalent du dict ``u`` du notebook (id, wardrobe, accessories, taste_vec, cos_*, caches)."""
    wardrobe: np.ndarray                  # indices du catalogue (vêtements + chaussures), triés
    accessories: np.ndarray               # indices des accessoires
    taste_vec: np.ndarray
    cos_sorted: np.ndarray
    cos_by_slot: dict[str, np.ndarray]
    cos_of: dict[int, float] = field(default_factory=dict)   # similarité de chaque pièce, issue du même calcul
    pers: dict[int, float] = field(default_factory=dict)
    cen: dict[int, float] = field(default_factory=dict)


def cos_stats(cat: Catalog, w: Sequence[int], tv: np.ndarray) -> dict[str, Any]:
    """Notebook ``_cos_stats`` : similarités triées au taste vector, globales et par slot."""
    w = np.asarray(w, dtype=int)
    cos = cat.emb[w] @ tv if len(w) else np.zeros(0, dtype=float)
    by_slot = {}
    for s in CORE_SLOTS:
        c = np.sort(np.array([cos[k] for k, i in enumerate(w) if cat.slot[int(i)] == s]))
        if len(c):
            by_slot[s] = c
    return dict(cos_sorted=np.sort(cos), cos_by_slot=by_slot,
                cos_of={int(i): float(c) for i, c in zip(w, cos)})


def make_user_state(cat: Catalog, wardrobe: Sequence[int], accessories: Sequence[int], taste_vec: np.ndarray) -> UserState:
    w = np.array(sorted(set(int(i) for i in wardrobe)), dtype=int)
    return UserState(wardrobe=w, accessories=np.array([int(i) for i in accessories], dtype=int),
                     taste_vec=np.asarray(taste_vec, dtype=float), **cos_stats(cat, w, taste_vec))


def variant_weights(variant: str, cfg: dict) -> tuple[dict[str, float], bool]:
    """Retourne (poids, contexte_actif). C'est exactement l'ablation B3."""
    if variant == "compat_only":
        return dict(compat=1.0, pers=0.0, ctx=0.0), False
    if variant == "+personalization":
        return dict(compat=cfg["w_compat"], pers=cfg["w_pers"], ctx=0.0), False
    if variant == "+context":
        return dict(compat=cfg["w_compat"], pers=cfg["w_pers"], ctx=cfg["w_ctx"]), True
    raise ValueError(variant)



def explain_diagnosis(d: dict) -> str:
    """Message lisible (notebook §5a)."""
    if d["status"] == "ok":
        return "Des tenues sont possibles."
    if d["status"] == "no_template":
        return "Aucune tenue : " + d["reason"] + "."
    if d["status"] == "missing_slots":
        parts = [f"{g['slot']} : " + ("aucune pièce dans la garde-robe" if g["reason"] == "none_owned"
                                      else f"{g['owned']} pièce(s) possédée(s) mais aucune adaptée à ce contexte")
                 for g in d["gaps"]]
        return ("Aucune tenue possible. Pièces manquantes -> " + " ; ".join(parts)
                + f" (template le plus proche : {d['closest_template']}).")
    return "Aucune tenue : les pièces existent mais aucune combinaison n'est assez compatible (seuil min_pair_final)."


class M4Engine:
    def __init__(self, cat: Catalog, compat_provider: CompatibilityProvider, rules: ContextRules,
                 cfg: Optional[dict] = None):
        cal = conf.calibration_for(compat_provider.info.version)       # D9 = A : version inconnue -> erreur
        self.cat = cat
        self.compat_provider = compat_provider
        self.rules = rules
        self.calibration = cal
        self.cfg = cfg if cfg is not None else conf.engine_cfg()
        self.cfg.update(cal.as_cfg())
        self.cfg["accessories"]["min_pair_acc"] = cal.min_pair_acc
        self.norm = dict(cal.norm)
        cat.bind_pair_cache(compat_provider.info.version)
        self.templates = self.cfg["templates"]
        self._validate_templates()

    # ------------------------------------------------------------------ configuration
    def _validate_templates(self) -> None:
        """validate_templates() du notebook (erreurs explicites au lieu d'assert)."""
        if not self.templates:
            raise ValueError("aucun template")
        for name, slots in self.templates.items():
            if not slots or len(set(slots)) != len(slots):
                raise ValueError(f"{name} : slots vides ou dupliqués")
            unknown = set(slots) - set(CORE_SLOTS)
            if unknown:
                raise ValueError(f"{name} : slots inconnus de la taxonomie {unknown}")
            if "DRESS" in slots and ({"TOP", "BOTTOM"} & set(slots)):
                raise ValueError(f"{name} : robe + haut/bas")

    # ------------------------------------------------------------------ compatibilité (§2)
    def compat(self, i: int, j: int) -> float:
        k = (i, j) if i < j else (j, i)
        v = self.cat.pair_cache.get(k)
        if v is None:
            out = self.compat_provider.score_pairs(self.cat, [k])
            if len(out) != 1:
                raise CompatContractError("score_pairs doit renvoyer un score par paire")
            v = float(out[0])
            if not (0.0 <= v <= 1.0) or math.isnan(v):
                raise CompatContractError(f"score de compatibilité hors [0, 1] : {v!r}")
            self.cat.pair_cache[k] = v
        return v

    def outfit_compat(self, ids):
        pairs = [(a, b, self.compat(a, b)) for a, b in itertools.combinations(ids, 2)]
        vals = [p[2] for p in pairs]
        mean = sum(vals) / len(vals)
        std = (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5
        return mean, std, min(vals), pairs

    # ------------------------------------------------------------------ personnalisation (§4)
    def pers_item(self, u: UserState, i: int) -> float:
        v = u.pers.get(i)
        if v is None:
            # Écart volontaire et documenté au notebook : pour une pièce de la garde-robe, c est lu dans le
            # même produit matriciel que la référence (cos_of), sinon l'arrondi BLAS de la machine peut faire
            # passer la pièce devant sa propre valeur et changer le percentile d'un ordinateur à l'autre.
            c = u.cos_of.get(i)
            if c is None:
                c = float(self.cat.emb[i] @ u.taste_vec)
            ref = u.cos_by_slot.get(self.cat.slot[i], u.cos_sorted)
            v = u.pers[i] = float(np.searchsorted(ref, c)) / len(ref)
        return v

    def centrality(self, u: UserState, i: int) -> float:
        v = u.cen.get(i)
        if v is None:
            others = [j for j in u.wardrobe if self.cat.slot[j] != self.cat.slot[i]]
            v = u.cen[i] = sum(self.compat(i, int(j)) for j in others) / max(1, len(others))
        return v

    # ------------------------------------------------------------------ moteur (§5)
    def item_prior(self, u, i, w, ctx):
        p = w["compat"] * self.centrality(u, i) + w["pers"] * self.pers_item(u, i)
        if ctx is not None:
            p += w["ctx"] * self.rules.item_context_score(self.cat, i, ctx)
        return p

    def allowed_templates(self, ctx, required_item, cfg=None):
        cfg = cfg or self.cfg
        out = {}
        for name, slots in cfg["templates"].items():
            if ctx is not None:
                rainy = self.rules.is_rainy(ctx)
                if ctx["temp_c"] > cfg["hot_c"] and "OUTERWEAR" in slots and not rainy:
                    continue
                if (ctx["temp_c"] < cfg["force_outer_c"] or rainy) and "OUTERWEAR" not in slots:
                    continue
            if required_item is not None and self.cat.slot[required_item] not in slots:
                continue
            out[name] = slots
        return out

    def build_pools(self, u, constraints, w, cfg, cap):
        ctx, req = constraints.get("context"), constraints.get("required_item")
        excluded = set(constraints.get("excluded_slots", []))
        pools = defaultdict(list)
        for i in u.wardrobe:
            i = int(i)
            if self.cat.slot[i] in excluded:
                continue
            if ctx is not None and not self.rules.item_allowed(self.cat, i, ctx):
                continue
            pools[self.cat.slot[i]].append(i)
        if req is not None:
            pools[self.cat.slot[req]] = [int(req)]          # pièce obligatoire : toujours autorisée
        if cap:
            for s in list(pools):
                if len(pools[s]) > cfg["pool_cap"] and not (req is not None and s == self.cat.slot[req]):
                    pools[s] = sorted(pools[s], key=lambda i: -self.item_prior(u, i, w, ctx))[:cfg["pool_cap"]]
        return pools

    def _expand(self, slots, pools, u, w, ctx, min_pair, beam_width):
        partial = [()]
        for s in slots:
            new = []
            for combo in partial:
                for it in pools[s]:
                    if all(self.compat(it, c) >= min_pair for c in combo):
                        new.append(combo + (it,))
            if beam_width and len(new) > beam_width:
                def ps(c):
                    if len(c) == 1:
                        return self.item_prior(u, c[0], w, ctx)
                    return sum(self.compat(a, b) for a, b in itertools.combinations(c, 2)) / (len(c) * (len(c) - 1) / 2)
                new = sorted(new, key=ps, reverse=True)[:beam_width]
            partial = new
        return partial

    def generate_outfit_candidates(self, u, constraints, w, cfg=None, mode="staged"):
        cfg = cfg or self.cfg
        ctx = constraints.get("context")
        cap = mode == "staged"
        pools = self.build_pools(u, constraints, w, cfg, cap)
        min_pair = cfg["min_pair"] if mode == "staged" else 0.0
        cands = []
        for name, slots in self.allowed_templates(ctx, constraints.get("required_item"), cfg).items():
            if any(len(pools.get(s, [])) == 0 for s in slots):
                continue
            est = 1
            for s in slots:
                est *= len(pools[s])
            beam = cfg["beam_width"] if (mode == "beam" or (mode == "staged" and est > cfg["max_full_combos"])) else None
            for combo in self._expand(slots, pools, u, w, ctx, min_pair, beam):
                cands.append((name, combo))
        return cands

    def prune_candidates(self, cands, cfg=None):
        cfg = cfg or self.cfg
        seen, out = set(), []
        for name, combo in cands:
            key = frozenset(combo)
            if key in seen:
                continue
            seen.add(key)
            if min(self.compat(a, b) for a, b in itertools.combinations(combo, 2)) >= cfg["min_pair_final"]:
                out.append((name, combo))
        return out

    def _nz(self, x, comp):
        if self.norm is None:
            return x
        mu, sd = self.norm[comp]
        return 1.0 / (1.0 + math.exp(-(x - mu) / sd))

    def raw_components(self, combo, u, ctx, lam):
        mean, std, mn, _ = self.outfit_compat(combo)
        pers = sum(self.pers_item(u, i) for i in combo) / len(combo)
        cx = (sum(self.rules.item_context_score(self.cat, i, ctx) for i in combo) / len(combo)
              if ctx is not None else 0.0)
        return dict(compat_mean=mean, compat_std=std, compat_min=mn, compat_agg=mean - lam * std,
                    personalization=pers, context=cx)

    def score_outfit(self, combo, u, ctx, w, lam):
        r = self.raw_components(combo, u, ctx, lam)
        tot = (w["compat"] * self._nz(r["compat_agg"], "compat_agg")
               + w["pers"] * self._nz(r["personalization"], "personalization")
               + w["ctx"] * self._nz(r["context"], "context")) / (w["compat"] + w["pers"] + w["ctx"])
        return dict(total=tot, compat_mean=r["compat_mean"], compat_std=r["compat_std"], compat_min=r["compat_min"],
                    compat_agg=r["compat_agg"], personalization=r["personalization"], context=r["context"])

    def unavoidable_items(self, u, required_item=None) -> set[int]:
        """Pièces vraiment inévitables : seules de leur slot dans TOUTE la garde-robe (ex. l'unique paire de
        chaussures), plus la pièce imposée. Les filtres du contexte n'entrent pas en compte : une pièce restée seule
        après filtrage n'est pas inévitable (sinon le Top-K se remplit de variantes d'une même tenue)."""
        by_slot = defaultdict(set)
        for i in u.wardrobe:
            by_slot[self.cat.slot[int(i)]].add(int(i))
        fixed = {next(iter(v)) for v in by_slot.values() if len(v) == 1}
        if required_item is not None:
            fixed.add(int(required_item))
        return fixed

    def _select_top_k(self, scored, k, diversify, cfg=None, fixed=None):
        cfg = cfg or self.cfg
        scored = sorted(scored, key=lambda x: -x[0]["total"])
        if not diversify:
            return scored[:k], set()
        closet = cfg.get("diversity_mode", "notebook") == "closet"
        fixed = set(fixed or ()) if closet else set()
        sel, relaxed, picked = [], set(), set()
        n_max = max((len(s[2]) for s in scored), default=0)
        base = cfg["max_shared"]
        for ms in range(base, max(n_max, base + 1)):
            for j, s in enumerate(scored):
                if len(sel) == k:
                    break
                if j in picked:
                    continue
                if all(len((set(s[2]) & set(t[2])) - fixed) <= min(ms, len(s[2]) - 1, len(t[2]) - 1) for t in sel):
                    sel.append(s)
                    picked.add(j)
                    if ms > base:
                        relaxed.add(len(sel) - 1)
            if len(sel) == k:
                break
        if closet:                                   # affichage par score décroissant (tri stable)
            order = sorted(range(len(sel)), key=lambda n: -sel[n][0]["total"])
            sel, relaxed = [sel[n] for n in order], {pos for pos, n in enumerate(order) if n in relaxed}
        return sel, relaxed

    def _evidence(self, combo):
        """Evidence = scores de paires du fournisseur de compatibilité (M3 en production) ; l'explication complète
        (faits structurés + texte validé) est servie par M3 : POST /m3/explain."""
        _, _, _, pairs = self.outfit_compat(combo)
        pl = [dict(a=self.cat.slot[a], b=self.cat.slot[b], a_idx=int(a), b_idx=int(b), score=round(c, 3),
                   colours=[self.cat.col[a], self.cat.col[b]]) for a, b, c in pairs]
        return dict(pairs=pl, weakest_pair=min(pl, key=lambda p: p["score"]))

    def recommend_core(self, u, context=None, required_item=None, top_k=conf.DEFAULT_TOP_K, variant="+context",
                       mode="staged", cfg=None, diversify=True, return_stats=False, prune_final=True):
        cfg = cfg or self.cfg
        t0 = time.perf_counter()
        w, _ = variant_weights(variant, cfg)
        ctx = context
        constraints = {"context": ctx, "required_item": required_item}
        cands = self.generate_outfit_candidates(u, constraints, w, cfg, mode)
        n_gen = len(cands)
        if mode != "exhaustive" and prune_final:
            cands = self.prune_candidates(cands, cfg)
        scored = [(self.score_outfit(combo, u, ctx, w, cfg["lam"]), name, combo) for name, combo in cands]
        fixed = self.unavoidable_items(u, required_item) if cfg.get("diversity_mode", "notebook") == "closet" else None
        top, relaxed = self._select_top_k(scored, top_k, diversify, cfg, fixed)
        res = [dict(template=name, scores={k: round(v, 4) for k, v in sc.items()},
                    items=[dict(idx=int(i), id=int(self.cat.catid[i]), slot=self.cat.slot[i], colour=self.cat.col[i],
                                article=self.cat.art[i]) for i in combo],
                    evidence=self._evidence(combo),
                    diversity=("relaxed" if j in relaxed else "strict" if diversify else "off"))
               for j, (sc, name, combo) in enumerate(top)]
        if return_stats:
            return res, dict(n_generated=n_gen, n_scored=len(scored), seconds=time.perf_counter() - t0)
        return res

    # ------------------------------------------------------------------ accessoires (§5, cellule 19)
    def pick_accessories(self, u, outfit, ctx, cfg=None, variant="+context", used=None):
        cfg = cfg or self.cfg
        acfg, pool = cfg["accessories"], u.accessories
        used = used if used is not None else {}
        if pool is None or len(pool) == 0:
            return []
        core = [x["idx"] for x in outfit["items"]]
        w, _ = variant_weights(variant if ctx is not None else "+personalization", cfg)
        den = w["compat"] + w["pers"] + w["ctx"]
        best = []
        for s in acfg["by_template"].get(outfit["template"], []):
            scored = []
            for i in map(int, pool):
                if self.cat.slot[i] != s:
                    continue
                if ctx is not None and not self.rules.item_allowed(self.cat, i, ctx):
                    continue
                cs = [self.compat(i, c) for c in core]
                if min(cs) < acfg["min_pair_acc"]:
                    continue
                raw = (w["compat"] * (sum(cs) / len(cs)) + w["pers"] * self.pers_item(u, i)
                       + (w["ctx"] * self.rules.item_context_score(self.cat, i, ctx) if ctx is not None else 0.0)) / den
                adj = raw - acfg["reuse_penalty"] * used.get(i, 0)
                scored.append((adj, raw, min(cs), i))
            if scored:
                best.append(max(scored))
        best.sort(reverse=True)
        return [dict(idx=i, id=int(self.cat.catid[i]), slot=self.cat.slot[i], colour=self.cat.col[i],
                     article=self.cat.art[i], score=round(raw, 4), compat_min=round(mn, 4))
                for adj, raw, mn, i in best[:acfg["max_per_outfit"]]]

    def recommend(self, u, context=None, required_item=None, top_k=conf.DEFAULT_TOP_K, accessories=False, **kw):
        """Wrapper du notebook : même contrat + option accessoires."""
        out = self.recommend_core(u, context, required_item, top_k, **kw)
        res = out[0] if isinstance(out, tuple) else out
        if accessories:
            used: dict[int, int] = {}
            for o in res:
                o["accessories"] = self.pick_accessories(u, o, context, kw.get("cfg", self.cfg),
                                                         kw.get("variant", "+context"), used)
                for a in o["accessories"]:
                    used[a["idx"]] = used.get(a["idx"], 0) + 1
        return out

    # ------------------------------------------------------------------ diagnostic (§5a)
    def diagnose(self, u, context=None, required_item=None, cfg=None, n_outfits=None):
        cfg = cfg or self.cfg
        ctx = context
        cons = dict(context=ctx, required_item=required_item)
        w = dict(compat=1.0, pers=0.0, ctx=0.0)
        pools = self.build_pools(u, cons, w, cfg, cap=False)
        owned = defaultdict(int)
        for i in u.wardrobe:
            owned[self.cat.slot[int(i)]] += 1
        valid = {s: len(pools.get(s, [])) for s in CORE_SLOTS}
        tmpl = self.allowed_templates(ctx, required_item, cfg)
        d = dict(status="ok", reason=None, closest_template=None, gaps=[], n_outfits=int(n_outfits or 0),
                 allowed_templates=list(tmpl),
                 slot_counts={s: dict(owned=owned.get(s, 0), valid=valid[s]) for s in CORE_SLOTS})
        if n_outfits:
            return d
        if not tmpl:
            d.update(status="no_template", reason="aucun template compatible avec ce contexte et cette pièce imposée")
            return d
        missing = {n: [s for s in slots if valid.get(s, 0) == 0] for n, slots in tmpl.items()}
        if all(missing.values()):
            best = min(missing, key=lambda n: len(missing[n]))
            gaps = [dict(slot=s, reason="none_owned" if owned.get(s, 0) == 0 else "none_valid_for_context",
                         owned=owned.get(s, 0), context=ctx) for s in missing[best]]
            d.update(status="missing_slots", closest_template=best, gaps=gaps,
                     reason="slot(s) sans pièce valide : " + ", ".join(missing[best]))
            return d
        n = len(self.prune_candidates(self.generate_outfit_candidates(u, cons, w, cfg, "staged"), cfg))
        d["n_outfits"] = n
        if n == 0:
            d.update(status="weak_pairs",
                     reason="les slots sont remplis mais aucune paire n'atteint le seuil de compatibilité")
        return d


def check_required_index(cat: Catalog, u: UserState, required_item: Optional[int]) -> None:
    """La pièce imposée doit appartenir à la garde-robe de l'utilisateur (jamais à un autre catalogue)."""
    if required_item is None:
        return
    if not (0 <= int(required_item) < len(cat)) or int(required_item) not in set(int(i) for i in u.wardrobe):
        raise CatalogError("pièce imposée absente de la garde-robe de cet utilisateur")


__all__ = ["M4Engine", "UserState", "make_user_state", "cos_stats", "variant_weights", "explain_diagnosis",
           "check_required_index", "CompatContractError", "VARIANTS", "ACCESSORY_SLOTS"]

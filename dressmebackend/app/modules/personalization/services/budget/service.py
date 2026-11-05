"""BudgetService : budget mensuel, achats, dépenses, gate, coût par port.

Règles (document, section Budget) :
- reste = budget - dépenses CONFIRMÉES du mois (un achat non confirmé ne compte pas) ;
- le coût par port est INFORMATIF : il n'entre ni dans le goût ni dans le gate ;
- le budget est une contrainte, jamais une partie du goût.

Un budget est valable pour un mois "YYYY-MM". Si le mois demandé n'a pas de ligne, on reprend le
dernier budget défini avant (un budget mensuel se reconduit tout seul). `today` est injectable
pour que les tests ne dépendent pas de la date réelle.
"""
from __future__ import annotations

import sqlite3
from datetime import date
from typing import Callable, Optional

from app.modules.personalization.config import Settings, settings as default_settings
from app.modules.personalization.contracts import AffordabilityDecision, BudgetState, PurchaseRecord, QuizAnswers

from .gate import decide


class BudgetService:
    def __init__(
        self, conn: sqlite3.Connection, cfg: Settings = default_settings,
        today: Callable[[], date] = date.today,
    ):
        self.conn = conn
        self.cfg = cfg
        self.today = today

    # ------------------------------------------------------------------ budget
    def current_month(self) -> str:
        return self.today().strftime("%Y-%m")

    def set_monthly_budget(self, user_id: str, amount_tnd: float, month: Optional[str] = None) -> BudgetState:
        self._require_user(user_id)
        if amount_tnd < 0:
            raise ValueError("le budget ne peut pas être négatif")
        month = month or self.current_month()
        BudgetState(user_id=user_id, month=month, monthly_budget_tnd=amount_tnd)   # valide le format du mois
        with self.conn:
            self.conn.execute(
                "INSERT INTO budgets(user_id, month, monthly_budget_tnd) VALUES (?,?,?) "
                "ON CONFLICT(user_id, month) DO UPDATE SET monthly_budget_tnd=excluded.monthly_budget_tnd",
                (user_id, month, amount_tnd),
            )
        return self.get_budget_state(user_id, month)  # type: ignore[return-value]

    def sync_budget_from_quiz(self, user_id: str, month: Optional[str] = None) -> Optional[BudgetState]:
        """Reprend le budget déclaré dans le quiz (si elle en a donné un). None sinon."""
        row = self._require_user(user_id)
        quiz = None if row["quiz_json"] is None else QuizAnswers.model_validate_json(row["quiz_json"])
        if quiz is None or quiz.monthly_budget_tnd is None:
            return None
        return self.set_monthly_budget(user_id, quiz.monthly_budget_tnd, month)

    def get_budget_state(self, user_id: str, month: Optional[str] = None) -> Optional[BudgetState]:
        """Budget, dépensé et reste du mois. None si aucun budget n'a jamais été défini."""
        self._require_user(user_id)
        month = month or self.current_month()
        row = self.conn.execute(
            "SELECT monthly_budget_tnd FROM budgets WHERE user_id=? AND month<=? ORDER BY month DESC LIMIT 1",
            (user_id, month),
        ).fetchone()
        if row is None:
            return None
        return BudgetState(
            user_id=user_id, month=month, monthly_budget_tnd=row["monthly_budget_tnd"],
            spent_tnd=self.spent_in_month(user_id, month),
        )

    def spent_in_month(self, user_id: str, month: str) -> float:
        r = self.conn.execute(
            "SELECT COALESCE(SUM(price_tnd), 0) s FROM purchases "
            "WHERE user_id=? AND confirmed=1 AND substr(purchased_on,1,7)=?", (user_id, month),
        ).fetchone()
        return round(r["s"], 3)

    # ------------------------------------------------------------------ achats
    def record_purchase(self, purchase: PurchaseRecord) -> int:
        """Enregistre un achat. Il ne compte dans les dépenses qu'une fois confirmé."""
        self._require_user(purchase.user_id)
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO purchases(user_id, title, price_tnd, item_id, confirmed, purchased_on) VALUES (?,?,?,?,?,?)",
                (purchase.user_id, purchase.title, purchase.price_tnd, purchase.item_id,
                 int(purchase.confirmed), purchase.purchased_on.isoformat()),
            )
        return int(cur.lastrowid)

    def confirm_purchase(self, purchase_id: int) -> None:
        with self.conn:
            cur = self.conn.execute("UPDATE purchases SET confirmed=1 WHERE id=?", (purchase_id,))
        if cur.rowcount == 0:
            raise KeyError(f"achat {purchase_id} inconnu")

    def cancel_purchase(self, purchase_id: int) -> None:
        """Supprime un achat (annulation, erreur de saisie) : le budget est rendu."""
        with self.conn:
            cur = self.conn.execute("DELETE FROM purchases WHERE id=?", (purchase_id,))
        if cur.rowcount == 0:
            raise KeyError(f"achat {purchase_id} inconnu")

    def list_purchases(self, user_id: str, month: Optional[str] = None) -> list[PurchaseRecord]:
        q = "SELECT * FROM purchases WHERE user_id=?"
        args: list = [user_id]
        if month:
            q += " AND substr(purchased_on,1,7)=?"
            args.append(month)
        rows = self.conn.execute(q + " ORDER BY purchased_on, id", args).fetchall()
        return [PurchaseRecord(user_id=r["user_id"], title=r["title"], price_tnd=r["price_tnd"],
                               item_id=r["item_id"], confirmed=bool(r["confirmed"]),
                               purchased_on=date.fromisoformat(r["purchased_on"])) for r in rows]

    # -------------------------------------------------------------------- gate
    def can_afford(self, user_id: str, price_tnd: float, month: Optional[str] = None) -> AffordabilityDecision:
        month = month or self.current_month()
        state = self.get_budget_state(user_id, month)
        return decide(user_id, month, price_tnd, None if state is None else state.remaining_tnd, self.cfg)

    # ------------------------------------------------------------ coût par port
    def cost_per_wear(self, user_id: str, item_id: str) -> Optional[float]:
        """Prix payé / nombre de ports. INFORMATIF. None si on ne connaît pas le prix ou si jamais porté."""
        p = self.conn.execute(
            "SELECT price_tnd FROM purchases WHERE user_id=? AND item_id=? AND confirmed=1 "
            "ORDER BY purchased_on DESC, id DESC LIMIT 1", (user_id, item_id),
        ).fetchone()
        w = self.conn.execute(
            "SELECT wears FROM wardrobe_items WHERE user_id=? AND item_id=?", (user_id, item_id),
        ).fetchone()
        if p is None or w is None or w["wears"] == 0:
            return None
        return round(p["price_tnd"] / w["wears"], 3)

    @staticmethod
    def projected_cost_per_wear(price_tnd: float, expected_wears: int) -> float:
        """Avant d'acheter : combien coûterait chaque port si on le porte `expected_wears` fois."""
        if expected_wears < 1:
            raise ValueError("expected_wears doit être >= 1")
        return round(price_tnd / expected_wears, 3)

    # ----------------------------------------------------------------- interne
    def _require_user(self, user_id: str) -> sqlite3.Row:
        row = self.conn.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
        if row is None:
            raise KeyError(f"utilisateur {user_id!r} inconnu")
        return row

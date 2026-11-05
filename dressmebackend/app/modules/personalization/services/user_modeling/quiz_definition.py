"""Le quiz comme DONNÉES : quiz_definition.json décrit les questions (en français), cette
couche les charge et vérifie qu'elles collent au contrat QuizAnswers.

Pourquoi des données plutôt que du code :
- l'écran React lit ce JSON et affiche le quiz : les questions ne sont écrites qu'à UN endroit ;
- changer un libellé ou traduire (arabe, darija) ne demande aucune modification de code ;
- `check_definition` détecte au test toute dérive entre le JSON et le contrat (une option
  manquante, un champ inexistant, une limite différente).

Les clés internes (`streetwear`, `black`...) restent en anglais ; seuls les libellés sont en français.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

from app.modules.personalization.contracts import (
    MAX_AVOIDED_COLORS,
    MAX_DISLIKED_STYLES,
    MAX_FAVORITE_STYLES,
    MAX_LIKED_COLORS,
    OCCASION_FREQ_MAX,
    OCCASION_FREQ_MIN,
    QUIZ_VERSION,
    Category,
    Color,
    Occasion,
    QuizAnswers,
    Style,
)

DEFINITION_PATH = Path(__file__).with_name("quiz_definition.json")


class QuizOption(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    label_fr: str
    description_fr: Optional[str] = None


class QuizQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    type: Literal["ranked_choice", "multi_choice", "frequency", "number"]
    field: str
    prompt_fr: str
    help_fr: Optional[str] = None
    required: bool = False
    options: list[QuizOption] = []
    min_choices: int = 0
    max_choices: Optional[int] = None
    scale_labels_fr: Optional[list[str]] = None     # frequency : l'indice = la valeur 0..3
    unit: Optional[str] = None                      # number
    min_value: Optional[float] = None               # number


class QuizDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str
    questions: list[QuizQuestion]


# champ de QuizAnswers -> énumération dont TOUTES les valeurs doivent être proposées
FIELD_ENUMS = {
    "favorite_styles": Style, "disliked_styles": Style,
    "liked_colors": Color, "avoided_colors": Color,
    "never_worn": Category, "occasion_frequency": Occasion,
}
# champ -> limite de choix imposée par le contrat
FIELD_MAX = {
    "favorite_styles": MAX_FAVORITE_STYLES, "disliked_styles": MAX_DISLIKED_STYLES,
    "liked_colors": MAX_LIKED_COLORS, "avoided_colors": MAX_AVOIDED_COLORS,
}


def load_quiz_definition(path: Optional[Path] = None) -> QuizDefinition:
    return QuizDefinition.model_validate(json.loads(Path(path or DEFINITION_PATH).read_text(encoding="utf-8")))


def check_definition(defn: QuizDefinition) -> list[str]:
    """Liste des incohérences entre la définition et le contrat QuizAnswers (vide = tout va bien)."""
    problems: list[str] = []
    if defn.version != QUIZ_VERSION:
        problems.append(f"version {defn.version!r} différente du contrat {QUIZ_VERSION!r}")

    contract_fields = set(QuizAnswers.model_fields) - {"quiz_version"}
    seen: dict[str, str] = {}
    ids = [q.id for q in defn.questions]
    if len(ids) != len(set(ids)):
        problems.append("identifiants de questions en double")

    for q in defn.questions:
        if q.field not in contract_fields:
            problems.append(f"{q.id}: le champ {q.field!r} n'existe pas dans QuizAnswers")
            continue
        if q.field in seen:
            problems.append(f"{q.id}: le champ {q.field!r} est déjà posé par {seen[q.field]}")
        seen[q.field] = q.id

        if not q.prompt_fr.strip():
            problems.append(f"{q.id}: question vide")

        enum = FIELD_ENUMS.get(q.field)
        if enum is not None:
            expected = {e.value for e in enum}
            got = [o.key for o in q.options]
            if set(got) != expected:
                problems.append(f"{q.id}: options {sorted(set(got) ^ expected)} manquantes ou en trop")
            if len(got) != len(set(got)):
                problems.append(f"{q.id}: options en double")
            if any(not o.label_fr.strip() for o in q.options):
                problems.append(f"{q.id}: libellé vide")
        if q.field in FIELD_MAX and q.max_choices != FIELD_MAX[q.field]:
            problems.append(f"{q.id}: max_choices={q.max_choices}, le contrat impose {FIELD_MAX[q.field]}")
        if q.type == "frequency":
            expected_len = OCCASION_FREQ_MAX - OCCASION_FREQ_MIN + 1
            if not q.scale_labels_fr or len(q.scale_labels_fr) != expected_len:
                problems.append(f"{q.id}: l'échelle doit avoir {expected_len} libellés")

    required_in_contract = {n for n, f in QuizAnswers.model_fields.items() if f.is_required()}
    asked_required = {q.field for q in defn.questions if q.required}
    if required_in_contract != asked_required:
        problems.append(f"champs obligatoires du contrat {sorted(required_in_contract)} "
                        f"!= questions obligatoires {sorted(asked_required)}")
    missing = contract_fields - set(seen)
    if missing:
        problems.append(f"champs du contrat jamais demandés : {sorted(missing)}")
    return problems

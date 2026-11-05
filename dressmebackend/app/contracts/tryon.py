"""VTO service public contracts: images are referenced via user-owned Wardrobe UUIDs."""
from __future__ import annotations
from typing import Literal
from uuid import UUID
from pydantic import BaseModel,ConfigDict,Field,model_validator

AccessoryKind=Literal['shoes','bag','hat','glasses','necklace','earrings','bracelet','ring','watch','scarf','belt']

class CoreRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    upper_item_id:UUID|None=None
    lower_item_id:UUID|None=None
    onepiece_item_id:UUID|None=None
    seed:int=Field(default=42,ge=0,le=2**32-1)
    long_edge:Literal[512,576,640,704,768]=640

    @model_validator(mode='after')
    def validate_slots(self):
        if self.onepiece_item_id and (self.upper_item_id or self.lower_item_id):
            raise ValueError('onepiece est incompatible avec upper/lower')
        if not any((self.upper_item_id,self.lower_item_id,self.onepiece_item_id)):
            raise ValueError('Sélectionne au moins un article')
        if self.upper_item_id and self.lower_item_id and self.upper_item_id==self.lower_item_id:
            raise ValueError('Même article dans deux slots')
        return self

class AccessoryRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    item_id:UUID
    kind:AccessoryKind
    seed:int=Field(default=42,ge=0,le=2**32-1)
    long_edge:Literal[512,576,640,704,768]=640

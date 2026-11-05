"""No model downloads and no database needed."""
from datetime import datetime,timezone
from uuid import uuid4
from app.contracts.item import ItemRepresentation

def main():
    now=datetime.now(timezone.utc)
    item_id,user_id,image_id,embedding_id=(uuid4() for _ in range(4))
    obj=ItemRepresentation.model_validate({
        'item_id':item_id, 'user_id':user_id, 'upload_kind':'accessory',
        'family':'jewelry','category':'ring',
        'attributes':{'primary_color':'silver','secondary_colors':['blue'],'style_tags':['elegant']},
        'images':[{'image_id':image_id,'storage_key':f'users/{user_id}/items/{item_id}/{image_id}.jpg',
                   'role':'original','mime_type':'image/jpeg','sha256':'a'*64,'width':640,'height':640}],
        'primary_image_id':image_id,
        'embedding':{'embedding_id':embedding_id,'source_image_id':image_id,'model_revision':'TEST_REVISION',
                     'source_scope':'full_image'},
        'created_at':now,'updated_at':now})
    print('P1 contract OK:',obj.family.value,obj.category,obj.embedding.dimension)
if __name__ == '__main__': main()

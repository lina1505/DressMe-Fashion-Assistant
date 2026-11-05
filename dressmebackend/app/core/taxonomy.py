"""DressMe vocabulary derived from selected model outputs, NOT from YOLOE."""
from __future__ import annotations
import re


def slug(value: str | None) -> str:
    x = (value or '').strip().casefold()
    return re.sub(r'[^a-z0-9]+', '_', x).strip('_') or 'unknown'


def clothing_category(raw: str | None) -> str:
    native = slug(raw)
    mappings = {
        'shirt_blouse': 'shirt', 'top_t_shirt_sweatshirt': 'top',
        't_shirt': 'tshirt', 'sweatshirt': 'sweatshirt',
        'trousers': 'pants', 'pant': 'pants', 'skirts': 'skirt',
        'shoe': 'unknown', 'bag_wallet': 'unknown', 'belt': 'unknown',
        'hat': 'unknown', 'glasses': 'unknown',
    }
    return mappings.get(native, native)


def accessory_family(master: str | None, sub: str | None, article: str | None) -> str:
    """Derive a *broad* family from native AutoCatalog predictions.

    It accepts every precise model articleType (even unseen labels) when its
    master/subcategory makes the broad family intelligible. It must NOT
    substitute a guessed exact type or infer a dress from a vague accessory.
    """
    m, s, a = slug(master), slug(sub), slug(article)
    headwear = {'headwear', 'hat', 'hats', 'cap', 'caps', 'beanie', 'beanies',
                'sun_hat', 'fedora', 'beret', 'bucket_hat'}
    footwear = {'footwear', 'shoe', 'shoes', 'sneaker', 'sneakers', 'sports_shoes',
                'casual_shoes', 'formal_shoes', 'boots', 'sandals', 'slippers',
                'heels', 'flats', 'flip_flops', 'loafers', 'trainers'}
    jewels = {'jewelry', 'jewellery', 'jewelery', 'rings', 'ring', 'earrings',
              'earring', 'bracelet', 'bracelets', 'bangle', 'bangles',
              'necklace', 'necklaces', 'pendant', 'chain', 'chains',
              'brooch', 'brooches', 'jewellery_set', 'jewelry_set'}
    watches = {'watch', 'watches', 'wrist_watch', 'smart_watch', 'wristwatches'}
    bags = {'bags', 'bag', 'handbag', 'handbags', 'backpack', 'backpacks',
            'rucksack', 'wallet', 'wallets', 'tote_bag', 'clutch', 'clutches',
            'purse', 'purses', 'satchel', 'sling_bag', 'duffel_bag'}
    # Explicit subcategory is preferred to single articles when broad label
    # family conflicts, except where the model taxonomy is known to use
    # Apparel/Headwear for hats.
    if s in headwear or a in headwear:
        return 'accessory'
    if m == 'footwear' or s in footwear or a in footwear:
        return 'footwear'
    if s in watches or a in watches:
        return 'watch'
    if s in jewels or a in jewels:
        return 'jewelry'
    if s in bags or a in bags:
        return 'bag'
    if m in {'apparel', 'clothing', 'garment', 'topwear', 'bottomwear', 'outerwear'}:
        # Recognize explicitly named accessory types in fashion/Apparel taxonomies.
        if s in {'scarves', 'scarf', 'belts', 'belt', 'gloves', 'glove', 'eyewear'}:
            return 'accessory'
        return 'unknown'
    if m in {'accessories', 'accessory', 'fashion_accessories'}:
        return 'accessory'
    return 'unknown'


def sleeves_applicable(master: str | None, category: str | None) -> bool:
    mc, c = slug(master), slug(category)
    return mc in {'topwear', 'outerwear', 'dress'} or c in {
        'shirt', 'tshirt', 'top', 'dress', 'blouse', 'sweater', 'hoodie',
        'coat', 'jacket', 'cardigan', 'sweatshirt', 'jumpsuit', 'suit'
    }


def collar_applicable(master: str | None, category: str | None) -> bool:
    return sleeves_applicable(master, category)

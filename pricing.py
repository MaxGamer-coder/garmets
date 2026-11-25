"""Stable, category-aware initial retail pricing for Other Garments V9."""
import hashlib
import math


def valid_price(value):
    return type(value) in (int, float) and 0 < value <= 1000000 and math.isfinite(value) and round(value, 2) == value


def suggested_price(product):
    name = str(product.get('name', '')).lower()
    category = str(product.get('category', '')).lower()
    def has(*words):
        return any(word in name for word in words)
    if has('designer', 'leather', 'blazer', 'club sheep'):
        prices = [1350, 1399, 1450, 1499, 1500]
    elif category == 'footwear':
        if has('slide', 'sandal', 'clog'):
            prices = [600, 649, 699, 749, 799]
        elif has('heel', 'platform shoes'):
            prices = [799, 849, 899, 949]
        elif has('boot'):
            prices = [1199, 1250, 1299, 1399, 1499]
        else:
            prices = [1099, 1199, 1250, 1299, 1399]
    elif category == 'accessories':
        if has('bag', 'duffel', 'tote'):
            prices = [699, 749, 799, 849, 899] if not has('duffel', 'handbag') else [849, 899, 949, 999]
        else:
            prices = [600, 649, 699]
    elif has('jacket', 'bomber', 'coat'):
        prices = [1099, 1199, 1299, 1399, 1499]
    elif has('set', 'outfit', 'tracksuit'):
        prices = [1199, 1299, 1399, 1499]
    elif has('hoodie'):
        prices = [899, 949, 999, 1099, 1199]
    elif has('sweater', 'sweatshirt', 'jeans', 'dress'):
        prices = [799, 849, 899, 949, 999]
    elif has('crop', 'basic', 'compression'):
        prices = [600, 649, 699]
    else:
        prices = [649, 699, 749, 799]
    seed = hashlib.sha256((str(product.get('id', '')) + ':' + name).encode()).digest()
    return prices[int.from_bytes(seed[:4], 'big') % len(prices)]

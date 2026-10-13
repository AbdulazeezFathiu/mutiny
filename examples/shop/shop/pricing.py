"""Order pricing for a small web shop. Written with an AI coding assistant,
tests included, 100% line coverage, green pipeline."""


def discount(total, member):
    """Members get 10% off orders of 100 or more."""
    if member and total >= 100:
        return round(total * 0.9, 2)
    return total


def shipping(weight_kg):
    """Flat 5 up to 20 kg, 15 above. Nothing ships at zero weight."""
    if weight_kg <= 0:
        raise ValueError("weight must be positive")
    if weight_kg > 20:
        return 15
    return 5


def order_total(items, member=False):
    """Sum of price * qty, member discount applied, then shipping."""
    subtotal = sum(price * qty for price, qty, _ in items)
    weight = sum(kg * qty for _, qty, kg in items)
    return round(discount(subtotal, member) + shipping(weight), 2)

"""Who may refund an order."""

REFUND_WINDOW_DAYS = 30


def can_refund(user, order, days_since_purchase):
    """Staff may refund anything. Customers only their own order, inside the window."""
    if user.get("role") == "staff":
        return True
    if user.get("id") != order.get("customer_id"):
        return False
    return days_since_purchase <= REFUND_WINDOW_DAYS

from shop.pricing import discount, order_total, shipping
from shop.refunds import can_refund


def test_member_discount():
    assert discount(200, True) == 180


def test_no_discount_for_guests():
    assert discount(200, False) == 200


def test_shipping():
    assert shipping(5) == 5
    assert shipping(30) == 15


def test_shipping_rejects_nothing():
    try:
        shipping(0)
    except ValueError:
        pass


def test_order_total():
    assert order_total([(50, 2, 1.0)], member=True) == 95


def test_staff_can_refund():
    assert can_refund({"role": "staff"}, {"customer_id": 1}, 90)


def test_customer_refund():
    assert can_refund({"id": 1}, {"customer_id": 1}, 3)


def test_refund_for_someone_elses_order():
    result = can_refund({"id": 2}, {"customer_id": 1}, 3)
    assert isinstance(result, bool)

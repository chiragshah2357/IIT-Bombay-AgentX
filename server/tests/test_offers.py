from app.pricing import parse_offer


def test_bank_percent_offer():
    o = parse_offer("10% off with HDFC cards")
    assert (o.kind, o.bank, o.percent_off) == ("bank", "HDFC", 10)


def test_bank_offer_with_cap():
    o = parse_offer("10% Instant Discount up to ₹1,250 on SBI Credit Card transactions")
    assert (o.kind, o.bank, o.percent_off, o.max_discount, o.flat_off) == ("bank", "SBI", 10, 1250, None)


def test_bundle_offer():
    o = parse_offer("Buy 2, min ₹7,500, get 20% off")
    assert (o.kind, o.min_qty, o.min_cart_value, o.percent_off) == ("bundle", 2, 7500, 20)


def test_coupon_flat():
    o = parse_offer("Apply ₹200 off coupon")
    assert (o.kind, o.flat_off) == ("coupon", 200)


def test_min_order_value():
    o = parse_offer("Extra 5% off on orders above ₹999")
    assert (o.percent_off, o.min_cart_value) == (5, 999)


def test_text_without_numbers_is_kept_as_other():
    o = parse_offer("No Cost EMI available")
    assert o.kind == "other" and o.percent_off is None and o.flat_off is None

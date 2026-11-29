from app.pricing import effective_price
from app.state import Listing, Offer, Payment


def make_listing(price=6000.0, delivery_fee=0.0, offers=None):
    return Listing(
        id="nike-1",
        store="Nike.com",
        title="Nike Pegasus 41",
        url="https://www.nike.com/in/t/pegasus-41",
        price=price,
        delivery_fee=delivery_fee,
        payment=Payment(),
        offers=offers or [],
        evidence_quote="MRP : ₹ 6,000",
    )


def test_no_offers_is_price_plus_delivery():
    eff = effective_price(make_listing(price=5000, delivery_fee=99), None)
    assert eff.unit_price == 5099
    assert eff.total == 5099
    assert eff.applied == []
    assert eff.unlock_hint is None


def test_bundle_offer_unlock_hint():
    offer = Offer(kind="bundle", text="Buy 2, min ₹7,500, get 20% off", percent_off=20, min_qty=2, min_cart_value=7500)
    eff = effective_price(make_listing(offers=[offer]), None)
    assert eff.unit_price == 6000  # not unlocked at qty 1
    assert eff.unlock_hint is not None
    assert eff.unlock_qty == 2
    assert eff.unlock_unit_price == 4800


def test_min_cart_value_met_applies():
    offer = Offer(kind="sale", text="20% off above ₹5,000", percent_off=20, min_cart_value=5000)
    eff = effective_price(make_listing(offers=[offer]), None)
    assert eff.unit_price == 4800
    assert eff.applied == ["20% off above ₹5,000"]


def test_bank_offer_unknown_cards_not_applied():
    offer = Offer(kind="bank", text="10% off with HDFC cards", percent_off=10, bank="HDFC")
    eff = effective_price(make_listing(price=5200, offers=[offer]), None)
    assert eff.unit_price == 5200
    assert eff.possible == ["10% off with HDFC cards"]


def test_bank_offer_applies_when_user_has_card():
    offer = Offer(kind="bank", text="10% off with HDFC cards", percent_off=10, bank="HDFC")
    eff = effective_price(make_listing(price=5200, offers=[offer]), ["hdfc"])
    assert eff.unit_price == 4680


def test_bank_offer_skipped_when_user_lacks_card():
    offer = Offer(kind="bank", text="10% off with HDFC cards", percent_off=10, bank="HDFC")
    eff = effective_price(make_listing(price=5200, offers=[offer]), ["ICICI"])
    assert eff.unit_price == 5200
    assert eff.possible == []


def test_max_discount_cap():
    offer = Offer(kind="bank", text="10% off up to ₹250", percent_off=10, max_discount=250, bank="SBI")
    eff = effective_price(make_listing(price=5000, offers=[offer]), ["SBI"])
    assert eff.unit_price == 4750


def test_bank_and_store_offer_stack_best_of_each_group():
    offers = [
        Offer(kind="coupon", text="₹200 off coupon", flat_off=200),
        Offer(kind="sale", text="5% off", percent_off=5),  # 250 off, better than coupon
        Offer(kind="bank", text="₹500 off HDFC", flat_off=500, bank="HDFC"),
    ]
    eff = effective_price(make_listing(price=5000, offers=offers), ["HDFC"])
    assert eff.unit_price == 4250
    assert set(eff.applied) == {"5% off", "₹500 off HDFC"}


def test_discount_never_below_zero():
    offer = Offer(kind="coupon", text="₹9,999 off", flat_off=9999)
    eff = effective_price(make_listing(price=500, offers=[offer]), None)
    assert eff.unit_price == 0

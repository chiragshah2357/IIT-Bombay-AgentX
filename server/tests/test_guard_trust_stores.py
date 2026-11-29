from app.guard import parse_price, price_in_text
from app.stores import STORES, stores_for
from app.trust import adjusted_rating


def test_price_formats_match():
    for text in ["₹5,000", "Rs. 5000", "5,000.00", "₹ 5,000", "INR 5000"]:
        assert parse_price(text) == 5000, text
    assert parse_price("₹ 4,799") == 4799
    assert parse_price("no price here") is None


def test_price_in_text_finds_indian_grouping():
    page = "Nike Pegasus 41\nMRP ₹ 6,000\nPrice ₹5,000.00 incl. of taxes\nBuy 2 get 20% off"
    assert price_in_text(5000, page)
    assert price_in_text(6000, page)


def test_price_not_in_page_is_rejected():
    page = "Nike Pegasus 41\nPrice ₹5,000"
    assert not price_in_text(4500, page)
    assert not price_in_text(500, "Price ₹5,000")  # no partial-number matches
    assert price_in_text(125000, "₹1,25,000")  # Indian digit grouping


def test_adjusted_rating_pulls_small_samples_toward_prior():
    assert adjusted_rating(None, None) is None
    few = adjusted_rating(4.9, 12)
    many = adjusted_rating(4.6, 8000)
    assert many > few
    assert abs(adjusted_rating(4.0, 1_000_000) - 4.0) < 0.01


def test_store_search_url_encodes_query():
    amazon = next(s for s in STORES if s.name == "Amazon")
    url = amazon.search_url("nike pegasus 41 & socks")
    assert url.startswith("https://www.amazon.in/s?k=")
    assert " " not in url and "&socks" not in url


def test_stores_for_category():
    names = {s.name for s in stores_for("fashion")}
    assert {"Myntra", "Ajio", "Amazon", "Flipkart"} <= names
    assert "BigBasket" not in names
    grocery = {s.name for s in stores_for("grocery")}
    assert "BigBasket" in grocery and "Myntra" not in grocery
    # unknown category falls back to general stores
    assert {s.name for s in stores_for("something-odd")} >= {"Amazon", "Flipkart"}


def test_price_filters_use_each_stores_own_format():
    amazon = next(s for s in STORES if s.name == "Amazon")
    flipkart = next(s for s in STORES if s.name == "Flipkart")
    assert amazon.search_url("anc earbuds", 500, 3000).endswith("&rh=p_36%3A50000-300000")
    assert amazon.search_url("coffee beans", None, 500).endswith("&rh=p_36%3A-50000")
    assert flipkart.search_url("anc earbuds", None, 3000).endswith(
        "&p%5B%5D=facets.price_range.from%3DMin&p%5B%5D=facets.price_range.to%3D3000")
    assert amazon.search_url("coffee") == "https://www.amazon.in/s?k=coffee"  # no budget, no filter
    myntra = next(s for s in STORES if s.name == "Myntra")
    assert "p_36" not in myntra.search_url("kurta", 500, 3000)  # stores without a known filter are unchanged

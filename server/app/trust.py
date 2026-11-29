"""Trust signals (rule-based agent): seller type and review-count-adjusted rating."""
from __future__ import annotations

from typing import Optional

from .state import Listing

PRIOR_RATING = 3.8   # what we assume about a product with no reviews
PRIOR_WEIGHT = 50    # how many reviews it takes to trust the shown rating


def adjusted_rating(rating: Optional[float], count: Optional[int]) -> Optional[float]:
    """Bayesian average: a 4.9 from 12 reviews ranks below a 4.6 from 8,000."""
    if rating is None:
        return None
    n = count or 0
    return round((rating * n + PRIOR_RATING * PRIOR_WEIGHT) / (n + PRIOR_WEIGHT), 3)


def assess(listing: Listing) -> dict:
    notes: list[str] = []
    if listing.is_official:
        notes.append("official / brand store seller")
    elif listing.seller:
        notes.append(f"sold by {listing.seller}")
    else:
        notes.append("seller not shown")
    if listing.review_count is not None and listing.review_count < 30:
        notes.append(f"only {listing.review_count} reviews")
    if listing.in_stock is False:
        notes.append("out of stock")
    return {
        "adjusted_rating": adjusted_rating(listing.rating, listing.review_count),
        "official": listing.is_official,
        "notes": notes,
    }

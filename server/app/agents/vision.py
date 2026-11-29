"""Vision agent: identifies the product in a shopper's photo so the stores can be searched for it."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ..llm import structured


class ProductGuess(BaseModel):
    is_product: bool = Field(description="false if the photo shows no buyable product")
    description: str = Field(description="search-ready description: brand, model, type, colour, key details")
    brand: str = Field(description="brand if visible or recognisable, else ''")
    product_type: str = Field(description="e.g. 'running shoes', 'wireless earbuds', 'ground coffee'")
    confidence: Literal["high", "medium", "low"] = Field(description="high only if brand AND model are identifiable")
    notes: str = Field(description="what you could not tell from the photo, else ''")


SYSTEM = """You are the Vision agent of a shopping assistant for Indian online stores.
Identify the product in the photo as precisely as the photo allows: brand, model/line, product type, colour,
material, size or pack if visible. Read any visible text or logos. Don't guess a model you can't see:
describe the closest product type and style instead and lower your confidence."""


async def run(ctx, media_type: str, b64: str, text: str) -> ProductGuess:
    return await structured(ctx, "Vision", SYSTEM, f"The shopper wrote: {text or '(nothing)'}", ProductGuess,
                            images=[(media_type, b64)])

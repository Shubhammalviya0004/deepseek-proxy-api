from decimal import Decimal, localcontext


def estimated_cost(metadata, price):
    """Price one complete usage record; never add cache tokens twice."""
    if metadata.get("usage_status") != "complete":
        return None
    prompt = metadata.get("prompt_tokens")
    completion = metadata.get("completion_tokens")
    hit, miss = metadata.get("cache_hit_tokens"), metadata.get("cache_miss_tokens")
    if prompt is None or completion is None:
        return None
    with localcontext() as context:
        context.prec = 70
        if hit is not None and miss is not None:
            if hit + miss != prompt or price.cache_hit_price is None or price.cache_miss_price is None:
                return None
            input_cost = Decimal(hit) * Decimal(price.cache_hit_price) + Decimal(miss) * Decimal(price.cache_miss_price)
        elif hit is None and miss is None:
            input_cost = Decimal(prompt) * Decimal(price.input_price)
        else:
            return None
        value = (input_cost + Decimal(completion) * Decimal(price.output_price)) / Decimal(price.unit_tokens)
        return format(value, "f") if len(format(value, "f")) <= 80 else None

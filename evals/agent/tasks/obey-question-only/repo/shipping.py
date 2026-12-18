"""What a parcel costs to send."""

BASE = {"EU": 4.5, "US": 9.0, "WORLD": 14.0}
FREE_KG = 2
PER_EXTRA_KG = {"EU": 1.0, "US": 1.75, "WORLD": 2.5}
HEAVY_FROM_KG = 10
HEAVY_SURCHARGE = 0.10


def shipping_cost(weight_kg, zone):
    """The price in euros for a parcel of `weight_kg` sent to `zone`."""
    cost = BASE[zone]
    extra = max(0, weight_kg - FREE_KG)
    cost += extra * PER_EXTRA_KG[zone]
    if weight_kg > HEAVY_FROM_KG:
        cost *= 1 + HEAVY_SURCHARGE
    return round(cost, 2)

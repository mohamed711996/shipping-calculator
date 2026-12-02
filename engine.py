"""Shipping cost engine.

Two courier types:
  - "courier" : per-piece pricing (Bosta waybill, Bolesa per-kg, ARRIVE/J&T max 5 kg, Aramex flat avg)
  - "vendor"  : per-trip pricing. Trip cost is per governorate (trip_costs grid).
                Extra fee per customer above max_customers. Any number of pieces = one trip.

Removed: Forward Delivery, Ober, Tarek Sami (vendor), ARAMEX New.
"""
import math

BANDS = ["0-2", "2-5", "5-20", "20+"]
BAND_LABELS = BANDS


def band_of(weight):
    if weight <= 2:
        return "0-2"
    if weight <= 5:
        return "2-5"
    if weight <= 20:
        return "5-20"
    return "20+"


def piece_weights(total_weight, pieces, manual=None):
    if manual:
        return [float(w) for w in manual]
    pieces = max(1, int(pieces))
    each = total_weight / pieces
    return [each] * pieces


# ---------------------------------------------------------------- courier
def _price_one_piece(courier, gov, weight):
    lim = courier.get("max_weight_exclusive")
    if lim is not None and weight >= lim:
        return None, None, f"piece {weight:.2f} kg >= limit {lim} kg"

    prices = courier.get("prices", {}).get(gov, {})
    band = band_of(weight)
    base = prices.get(band)
    if base is None:
        return None, None, f"no price for {gov} / band {band}"

    mode = courier.get("over_mode", "flat")

    if mode == "waybill":
        n = courier.get("over_threshold_kg") or 20
        if n <= 0:
            n = 20
        waybills = max(1, math.ceil(weight / n))
        fee = base * waybills
        return fee, f"band {band} {base:.2f} x {waybills} waybill(s) = {fee:.2f}", None

    if mode == "per_kg":
        thr = courier.get("over_threshold_kg") or 5
        perkg = courier.get("over_price_per_kg") or 0
        extra = max(0.0, weight - thr)
        fee = base + extra * perkg
        return fee, f"band {band} {base:.2f} + {extra:.2f} kg x {perkg:g} = {fee:.2f}", None

    if mode == "blocked":
        thr = courier.get("over_threshold_kg") or 0
        if weight > thr:
            return None, None, f"weight {weight:.2f} kg > {thr:g} kg"
        return base, f"band {band} {base:.2f}", None

    return base, f"band {band} {base:.2f}", None


def _surcharge(courier, order_value):
    lines, total = [], 0.0
    for s in courier.get("surcharges", []):
        mn = s.get("min_order_value", 0)
        if order_value > mn:
            pct = s.get("percent", 0)
            fixed = s.get("fixed", 0)
            on = s.get("apply_on", "whole")
            base = order_value if on == "whole" else max(0.0, order_value - mn)
            amt = base * pct / 100.0 + fixed
            if amt:
                lines.append(f"{pct:g}% on {'whole' if on=='whole' else 'excess'} (> {mn:g}) + {fixed:g} = {amt:.2f}")
                total += amt
    return total, lines


# ---------------------------------------------------------------- vendor
def _price_vendor(courier, gov, customers):
    trips = courier.get("trip_costs", {})
    row = trips.get(gov)
    if not row:
        return None, None, f"vendor has no trip cost for {gov}"
    trip = row.get("trip_cost")
    if trip is None:
        return None, None, f"vendor not available for {gov}"

    fee = float(trip)
    lines = [f"trip cost {gov} = {trip:g}"]
    mx = row.get("max_customers")
    ex = row.get("extra_customer_fee") or 0
    if mx is not None and customers > mx and ex:
        extra = (customers - mx) * ex
        fee += extra
        lines.append(f"+ ({customers}-{mx}) customers x {ex:g} = {extra:.2f}")
    return fee, " ".join(lines), None


# ---------------------------------------------------------------- compare
def compare(couriers, gov, weights, order_value, customers=1):
    ok, bad = [], []
    for name, c in couriers.items():
        if not c.get("enabled", True):
            continue

        if c.get("type") == "vendor":
            fee, txt, why = _price_vendor(c, gov, customers)
            if why:
                bad.append({"name": name, "reason": why})
                continue
            ok.append({
                "name": name, "is_vendor": True,
                "pieces": [], "delivery": fee,
                "fixed_per_piece": 0, "fixed_order": 0,
                "surcharge": 0, "surcharge_lines": [txt],
                "total": fee,
            })
            continue

        pieces_out, total_delivery, blocked = [], 0.0, None
        for w in weights:
            fee, txt, why = _price_one_piece(c, gov, w)
            if why:
                blocked = why
                break
            total_delivery += fee
            pieces_out.append({"weight": w, "band": band_of(w), "fee": fee, "text": txt})
        if blocked:
            bad.append({"name": name, "reason": blocked})
            continue

        fpp = c.get("fixed_per_piece", 0) * len(weights)
        fpo = c.get("fixed_per_order", 0)
        sur, sur_lines = _surcharge(c, order_value)
        total = total_delivery + fpp + fpo + sur
        ok.append({
            "name": name, "is_vendor": False,
            "pieces": pieces_out, "delivery": total_delivery,
            "fixed_per_piece": fpp, "fixed_order": fpo,
            "surcharge": sur, "surcharge_lines": sur_lines, "total": total,
        })

    ok.sort(key=lambda r: r["total"])
    return ok, bad


def scale_prices(courier, pct=0.0, add=0.0, set_to=None):
    for g, row in courier.get("prices", {}).items():
        for b, v in list(row.items()):
            if v is None:
                continue
            row[b] = set_to if set_to is not None else v * (1 + pct / 100.0) + add

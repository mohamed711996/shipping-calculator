"""Shipping cost engine.

Per-piece pricing rules:
  - bosta_waybill : first 20 kg = 1 waybill, then a NEW waybill per started 20 kg block
  - bolesa_perkg  : first 5 kg = band price, then +EGP per kg above 5
  - flat          : band price only (Forward Delivery, Ober, Aramex ...)
  - max_weight    : courier blocked if ANY piece >= max_weight (ARRIVE, J&T = 5 kg)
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
    """Manual list wins; otherwise split evenly."""
    if manual:
        return [float(w) for w in manual]
    pieces = max(1, int(pieces))
    each = total_weight / pieces
    return [each] * pieces


def _price_one_piece(courier, gov, weight):
    """Return (fee, explanation, blocked_reason or None)."""
    # hard per-courier weight limit
    lim = courier.get("max_weight_exclusive")
    if lim is not None and weight >= lim:
        return None, None, f"piece {weight:.2f} kg >= limit {lim} kg"

    prices = courier.get("prices", {}).get(gov, {})
    band = band_of(weight)
    base = prices.get(band)
    if base is None:
        return None, None, f"no price for {gov} / band {band}"

    mode = courier.get("over_mode", "flat")

    # ---- Bosta: new waybill every N kg
    if mode == "waybill":
        n = courier.get("over_threshold_kg") or 20
        if n <= 0:
            n = 20
        waybills = max(1, math.ceil(weight / n))
        fee = base * waybills
        txt = f"band {band} price {base:.2f} x {waybills} waybill(s) (every {n:g} kg) = {fee:.2f}"
        return fee, txt, None

    # ---- Bolesa: first 5 kg, then +per kg
    if mode == "per_kg":
        thr = courier.get("over_threshold_kg") or 5
        perkg = courier.get("over_price_per_kg") or 0
        extra_kg = max(0.0, weight - thr)
        fee = base + extra_kg * perkg
        txt = f"band {band} price {base:.2f} + {extra_kg:.2f} kg x {perkg:g} = {fee:.2f}"
        return fee, txt, None

    # ---- blocked above threshold (not used if max_weight set, but kept)
    if mode == "blocked":
        thr = courier.get("over_threshold_kg") or 0
        if weight > thr:
            return None, None, f"weight {weight:.2f} kg > blocked threshold {thr:g} kg"
        return base, f"band {band} price {base:.2f}", None

    # ---- flat
    return base, f"band {band} price {base:.2f}", None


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


def compare(couriers, gov, weights, order_value):
    """Return (ok_list_sorted, blocked_list)."""
    ok, bad = [], []
    for name, c in couriers.items():
        if not c.get("enabled", True):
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
            "name": name, "pieces": pieces_out, "delivery": total_delivery,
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
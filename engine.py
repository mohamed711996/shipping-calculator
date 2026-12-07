"""Shipping cost engine.

Types:
  - "courier" : per-piece pricing (Bosta waybill, Bolesa per-kg, ARRIVE/J&T max 5 kg, Aramex flat avg)
  - "vendor"  : per-trip pricing per governorate (trip_costs grid).

Old data analysis rules:
  - aramex / ober  -> treated as courier (per-piece)
  - any other old company -> treated as vendor (total weight, ceil(weight/15) trips)
  - fair comparison: keep the cheaper of old vs new (min)
Removed: Forward Delivery, Ober, Tarek Sami (vendor), ARAMEX New.
"""
import math

BANDS = ["0-2", "2-5", "5-20", "20+"]
BAND_LABELS = BANDS
VENDOR_MAX_KG = 15  # fixed in Old data analysis

ZONE_MAP = {
    "Al Sharqia": "delta & Alex 20",
    "Alexandria": "delta & Alex 20",
    "Asyut": "Sohag",
    "Beheira": "delta & Alex 20",
    "Beni Suef": "Sohag",
    "Cairo": "Cairo & Giza 20",
    "Dakahlia": "delta & Alex 20",
    "Damietta": "delta & Alex 20",
    "Faiyum": "Sohag",
    "Gharbia": "delta & Alex 20",
    "Giza": "Cairo & Giza 20",
    "Hurghada": "Aswan",
    "Ismailia": "delta & Alex 20",
    "Kafr el-Sheikh": "delta & Alex 20",
    "Minya": "Sohag",
    "Monufia": "delta & Alex 20",
    "Qalyubia": "delta & Alex 20",
    "Qena": "Aswan",
    "Sohag": "Sohag",
    "Suez": "delta & Alex 20",
}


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


# ---------------------------------------------------------------- vendor (Calculator)
def _price_vendor(courier, gov, customers):
    trips_cfg = courier.get("trip_costs", {})
    row = trips_cfg.get(gov)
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


# ---------------------------------------------------------------- old data analysis
def analyze_old_data(couriers, df, scenarios=(0.009, 0.008, 0.003)):
    import pandas as pd

    def _num(v, default=0.0):
        try:
            if v is None:
                return default
            if isinstance(v, float) and pd.isna(v):
                return default
            if isinstance(v, str):
                v = v.strip()
                if v in ("", "#N/A", "N/A", "nan", "NaN"):
                    return default
            f = float(v)
            if pd.isna(f):
                return default
            return f
        except (TypeError, ValueError):
            return default

    def _int(v, default=1):
        try:
            if v is None:
                return default
            if isinstance(v, float) and pd.isna(v):
                return default
            if isinstance(v, str):
                v = v.strip()
                if v in ("", "#N/A", "N/A", "nan", "NaN"):
                    return default
            f = float(v)
            if pd.isna(f):
                return default
            return max(1, int(round(f)))
        except (TypeError, ValueError):
            return default

    def _is_vendor_old(company_name):
        n = (company_name or "").strip().lower()
        if not n:
            return True
        if "aramex" in n or "أرامكس" in n:
            return False
        if "اوبر" in n or "أوبر" in n or "ober" in n or "uber" in n:
            return False
        return True

    def _vendor_cost_in_analysis(courier, gov, total_weight, customers):
        trips_cfg = courier.get("trip_costs", {})
        row = trips_cfg.get(gov)
        if not row:
            return None
        trip = row.get("trip_cost")
        if trip is None:
            return None
        trips = max(1, math.ceil(total_weight / VENDOR_MAX_KG))
        fee = float(trip) * trips
        mx = row.get("max_customers")
        ex = row.get("extra_customer_fee") or 0
        if mx is not None and customers > mx and ex:
            fee += (customers - mx) * ex
        return fee

    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]

    rows = []
    for _, r in df.iterrows():
        state = str(r.get("State", "")).strip()
        if not state or state.lower() == "nan":
            continue
        rows.append({
            "State": state,
            "bolesa": r.get("number of bolesa"),
            "company_old": str(r.get("شركة الشحن", "")).strip(),
            "total_sales": _num(r.get("Sum of Total Sales")),
            "shipping_old": _num(r.get("Sum of Shipping Fees")),
            "cust_old": _num(r.get("Sum of customer Fees")),
            "weight": _num(r.get("Sum of Wighted Per product")),
            "pieces": _int(r.get("count of pices"), 1),
        })

    base = pd.DataFrame(rows)
    if base.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    group_customers = base.groupby(["State", "bolesa"]).size().to_dict()

    detail_rows = []
    for _, r in base.iterrows():
        state = r["State"]
        gov_key = state.split(" (")[0] if " (" in state else state
        total_weight = max(r["weight"], 0.01)
        pieces = max(int(r["pieces"]), 1)
        piece_weights = [total_weight / pieces] * pieces
        customers = group_customers.get((state, r["bolesa"]), 1)

        ok_courier, _ = compare(couriers, gov_key, piece_weights, r["total_sales"], customers)
        courier_best = ok_courier[0] if ok_courier else None

        vendor_best = None
        vendor_best_cost = None
        if _is_vendor_old(r["company_old"]):
            for name, c in couriers.items():
                if c.get("type") != "vendor" or not c.get("enabled", True):
                    continue
                fee = _vendor_cost_in_analysis(c, gov_key, total_weight, customers)
                if fee is None:
                    continue
                if vendor_best_cost is None or fee < vendor_best_cost:
                    vendor_best_cost = fee
                    vendor_best = {"name": name, "total": fee}

        candidates = []
        if courier_best:
            candidates.append({"name": courier_best["name"], "total": courier_best["total"], "type": "courier"})
        if vendor_best:
            candidates.append({"name": vendor_best["name"], "total": vendor_best["total"], "type": "vendor"})
        if not candidates:
            continue
        best = min(candidates, key=lambda x: x["total"])

        old_cost = r["shipping_old"]
        new_cost = best["total"]

        if old_cost <= new_cost:
            best_option = "Old (keep)"
            final_cost = old_cost
        else:
            best_option = best["name"]
            final_cost = new_cost

        rec = {
            "State": state,
            "Bolesa": r["bolesa"],
            "Old company": r["company_old"],
            "Old cost": round(old_cost, 2),
            "Old customer pays": round(r["cust_old"], 2),
            "Best new company": best["name"],
            "Best new type": "فيندور" if best["type"] == "vendor" else "شركة شحن",
            "New cost (cheapest)": round(new_cost, 2),
            "Best option": best_option,
            "Final cost": round(final_cost, 2),
            "Saving vs old cost": round(old_cost - final_cost, 2),
            "Total sales": round(r["total_sales"], 2),
            "Weight (kg)": round(total_weight, 2),
            "Pieces": pieces,
            "Customers": customers,
        }
        for sc in scenarios:
            company_share = r["total_sales"] * sc
            company_pays = min(final_cost, company_share)
            customer_pays = max(0.0, final_cost - company_share)
            rec[f"Company pays @{sc*100:.1f}%"] = round(company_pays, 2)
            rec[f"Customer pays @{sc*100:.1f}%"] = round(customer_pays, 2)
        detail_rows.append(rec)

    detail = pd.DataFrame(detail_rows)
    if detail.empty:
        return pd.DataFrame(), detail, pd.DataFrame()

    # ---- Governorate summary
    summary_rows = []
    for gov, g in base.groupby("State"):
        old_cost = g["shipping_old"].sum()
        old_we = max(0.0, old_cost - g["cust_old"].sum())
        n_orders = len(g)
        gov_detail = detail[detail["State"] == gov]
        new_cost = gov_detail["Final cost"].sum()
        total_sales = g["total_sales"].sum()
        avg_order_value = total_sales / n_orders if n_orders else 0
        avg_new_cost = new_cost / n_orders if n_orders else 0
        for sc in scenarios:
            company_share = (g["total_sales"] * sc).sum()
            company_pays = min(new_cost, company_share)
            customer_pays = max(0.0, new_cost - company_share)
            saving = old_we - company_pays
            saving_pct_total_cost = ((old_cost - new_cost) / old_cost * 100) if old_cost else 0
            saving_pct_company = (saving / old_we * 100) if old_we else 0
            avg_customer_pays = customer_pays / n_orders if n_orders else 0
            avg_company_pays = company_pays / n_orders if n_orders else 0
            customer_pays_pct = (customer_pays / new_cost * 100) if new_cost else 0
            summary_rows.append({
                "State": gov,
                "Scenario": f"{sc*100:.1f}%",
                "Orders": n_orders,
                "Old cost": round(old_cost, 2),
                "New cost (cheapest)": round(new_cost, 2),
                "Cost saving (EGP)": round(old_cost - new_cost, 2),
                "Cost saving %": round(saving_pct_total_cost, 1),
                "Company pays": round(company_pays, 2),
                "Customer pays": round(customer_pays, 2),
                "Old we paid": round(old_we, 2),
                "Saving": round(saving, 2),
                "Saving % (on company)": round(saving_pct_company, 1),
                "Avg saving per order": round(saving / n_orders, 2) if n_orders else 0,
                "Avg order value": round(avg_order_value, 2),
                "Avg new cost (per order)": round(avg_new_cost, 2),
                "Avg customer pays (per order)": round(avg_customer_pays, 2),
                "Avg company pays (per order)": round(avg_company_pays, 2),
                "Customer pays %": round(customer_pays_pct, 1),
            })

    summary = pd.DataFrame(summary_rows)

    # ---- Grand totals
    totals_rows = []
    for sc in scenarios:
        sub = summary[summary["Scenario"] == f"{sc*100:.1f}%"]
        old_cost_total = detail["Old cost"].sum()
        new_cost_total = detail["Final cost"].sum()
        old_we_total = sub["Old we paid"].sum()
        company_pays_total = sub["Company pays"].sum()
        customer_pays_total = sub["Customer pays"].sum()
        saving = old_we_total - company_pays_total
        saving_pct_total_cost = ((old_cost_total - new_cost_total) / old_cost_total * 100) if old_cost_total else 0
        saving_pct_company = (saving / old_we_total * 100) if old_we_total else 0
        n_orders_total = len(detail)
        totals_rows.append({
            "State": "Grand Total",
            "Scenario": f"{sc*100:.1f}%",
            "Orders": n_orders_total,
            "Old cost": round(old_cost_total, 2),
            "New cost (cheapest)": round(new_cost_total, 2),
            "Cost saving (EGP)": round(old_cost_total - new_cost_total, 2),
            "Cost saving %": round(saving_pct_total_cost, 1),
            "Company pays": round(company_pays_total, 2),
            "Customer pays": round(customer_pays_total, 2),
            "Old we paid": round(old_we_total, 2),
            "Saving": round(saving, 2),
            "Saving % (on company)": round(saving_pct_company, 1),
            "Avg saving per order": round(saving / n_orders_total, 2) if n_orders_total else 0,
            "Avg order value": round(detail["Total sales"].sum() / n_orders_total, 2) if n_orders_total else 0,
            "Avg new cost (per order)": round(new_cost_total / n_orders_total, 2) if n_orders_total else 0,
            "Avg customer pays (per order)": round(customer_pays_total / n_orders_total, 2) if n_orders_total else 0,
            "Avg company pays (per order)": round(company_pays_total / n_orders_total, 2) if n_orders_total else 0,
            "Customer pays %": round((customer_pays_total / new_cost_total * 100) if new_cost_total else 0, 1),
        })
    totals = pd.DataFrame(totals_rows)
    summary_full = pd.concat([summary, totals], ignore_index=True)

    # ---- Zone summary (customer pays average per zone)
    detail["Zone"] = detail["State"].str.split(" (", regex=False).str[0].map(ZONE_MAP).fillna("Other")
    zone_rows = []
    for zone, gz in detail.groupby("Zone"):
        n = len(gz)
        if n == 0:
            continue
        for sc in scenarios:
            company_share = (gz["Total sales"] * sc).sum()
            new_cost_zone = gz["Final cost"].sum()
            company_pays_zone = min(new_cost_zone, company_share)
            customer_pays_zone = max(0.0, new_cost_zone - company_share)
            zone_rows.append({
                "Zone": zone,
                "Scenario": f"{sc*100:.1f}%",
                "Orders": n,
                "New cost": round(new_cost_zone, 2),
                "Company pays": round(company_pays_zone, 2),
                "Customer pays": round(customer_pays_zone, 2),
                "Avg customer pays (per order)": round(customer_pays_zone / n, 2),
                "Avg company pays (per order)": round(company_pays_zone / n, 2),
                "Avg order value": round(gz["Total sales"].sum() / n, 2),
                "Customer pays %": round((customer_pays_zone / new_cost_zone * 100) if new_cost_zone else 0, 1),
            })
    zone_df = pd.DataFrame(zone_rows)

    return summary_full, detail, zone_df

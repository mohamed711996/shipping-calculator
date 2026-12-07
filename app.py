import copy, json, os
import pandas as pd
import streamlit as st

import engine

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_FILE = os.path.join(APP_DIR, "default_couriers.json")
SAVE_FILE = os.path.join(APP_DIR, "couriers.json")
BANDS = engine.BANDS
NEW = "➕ New courier"
TRIP_TYPES = ["دبابة", "نقل"]

EGYPT_GOVS = [
    "Cairo", "Giza", "Alexandria", "Al Sharqia", "Asyut", "Beheira", "Beni Suef",
    "Dakahlia", "Faiyum", "Gharbia", "Hurghada", "Ismailia", "Kafr el-Sheikh",
    "Minya", "Monufia", "Qalyubia", "Qena", "Sohag", "Suez", "Delta", "Aswan",
    "Sina", "North Coast", "Matrouh", "Red Sea", "New Valley", "Luxor", "Damietta",
]

st.set_page_config(page_title="Shipping calculator", page_icon="📦", layout="wide")


def load_defaults():
    with open(DEFAULT_FILE, encoding="utf-8") as f:
        return json.load(f)


def load_couriers():
    if os.path.exists(SAVE_FILE):
        try:
            with open(SAVE_FILE, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    return load_defaults()


def persist():
    st.session_state["ver"] = st.session_state.get("ver", 0) + 1
    try:
        with open(SAVE_FILE, "w", encoding="utf-8") as f:
            json.dump(st.session_state["couriers"], f, indent=1, ensure_ascii=False)
    except OSError:
        st.warning("Could not save couriers.json; use the download in the sidebar.")


if "couriers" not in st.session_state:
    st.session_state["couriers"] = load_couriers()
couriers = st.session_state["couriers"]


def all_governorates():
    s = set()
    for c in couriers.values():
        if c.get("type") == "vendor":
            s.update(c.get("trip_costs", {}).keys())
        else:
            s.update(c.get("prices", {}).keys())
    return sorted(s) or ["Cairo"]


def flash(msg):
    st.session_state["flash"] = msg


# ---------------- sidebar
with st.sidebar:
    st.header("Couriers in the comparison")
    for name, c in couriers.items():
        label = name + (" (فيندور)" if c.get("type") == "vendor" else "")
        c["enabled"] = st.checkbox(label, value=c.get("enabled", True), key="en_" + name)
    st.caption("Untick to exclude. طارق سامي/أوبر/Forward Delivery/أرامكس نيو مش موجودين.")
    st.divider()
    st.download_button("Download prices (JSON)",
                       json.dumps(couriers, indent=1, ensure_ascii=False),
                       file_name="couriers.json")
    up = st.file_uploader("Load prices (JSON)", type=["json"])
    if up is not None and st.button("Apply uploaded prices"):
        try:
            st.session_state["couriers"] = json.load(up)
            persist()
            st.rerun()
        except ValueError:
            st.error("Not a valid JSON.")
    if st.checkbox("Reset everything to default prices"):
        if st.button("Reset to defaults"):
            st.session_state["couriers"] = load_defaults()
            persist()
            st.rerun()

if st.session_state.get("flash"):
    st.success(st.session_state.pop("flash"))

st.title("📦 Shipping calculator — couriers + vendors")
tab_calc, tab_edit, tab_old, tab_help = st.tabs(
    ["Calculator", "Edit / add", "Old data analysis", "Help"])


# ---------------- calculator
with tab_calc:
    govs = all_governorates()
    c1, c2, c3 = st.columns(3)
    gov = c1.selectbox("Governorate", govs, index=govs.index("Cairo") if "Cairo" in govs else 0)
    value = c2.number_input("Order value to collect (EGP)", min_value=0.0, value=500.0, step=100.0)
    customers = c3.number_input("Number of customers (for vendors)", min_value=1, max_value=1000, value=1, step=1)

    st.subheader("Piece weights (each piece on its own)")
    n_pieces = st.number_input("Number of pieces", min_value=1, max_value=50, value=1, step=1)
    weights = []
    cols = st.columns(min(int(n_pieces), 5))
    for i in range(int(n_pieces)):
        w = cols[i % len(cols)].number_input(
            f"Piece {i+1} weight (kg)", min_value=0.1, value=1.0, step=0.5, key=f"w{i}")
        weights.append(float(w))
    st.caption(f"{len(weights)} piece(s): " + ", ".join(f"{w:.2f} kg" for w in weights)
               + f"  |  total {sum(weights):.2f} kg")

    ok, bad = engine.compare(couriers, gov, weights, value, customers)

    if not ok:
        st.error("No courier/vendor available for this order.")
    else:
        m1, m2 = st.columns(2)
        m1.metric("Cheapest", ok[0]["name"], f"EGP {ok[0]['total']:,.2f}")
        if len(ok) > 1:
            m2.metric("Runner-up", ok[1]["name"], f"+EGP {ok[1]['total'] - ok[0]['total']:,.2f}",
                      delta_color="inverse")

        rows = []
        best = ok[0]["total"]
        for i, r in enumerate(ok, 1):
            wt = sum(p["weight"] for p in r["pieces"]) if r["pieces"] else None
            rows.append({
                "Rank": i,
                "Courier": r["name"] + (" (فيندور)" if r.get("is_vendor") else ""),
                "Type": "فيندور" if r.get("is_vendor") else "شركة شحن",
                "Delivery (EGP)": round(r["delivery"], 2),
                "Extra fees (EGP)": round(r["surcharge"] + r["fixed_per_piece"] + r["fixed_order"], 2),
                "Total (EGP)": round(r["total"], 2),
                "vs cheapest (EGP)": round(r["total"] - best, 2),
                "EGP per kg": round(r["total"] / wt, 2) if wt else None,
            })
        df = pd.DataFrame(rows)
        st.dataframe(df, hide_index=True, use_container_width=True)
        st.bar_chart(df.set_index("Courier")["Total (EGP)"])

        with st.expander("How each price was calculated"):
            for r in ok:
                tag = " (فيندور)" if r.get("is_vendor") else ""
                st.markdown(f"**{r['name']}{tag}**: total EGP {r['total']:,.2f}")
                for i, p in enumerate(r["pieces"], 1):
                    st.markdown(f"- piece {i} ({p['weight']:.2f} kg, band {p['band']}): {p['text']} = {p['fee']:,.2f}")
                if r["fixed_per_piece"]:
                    st.markdown(f"- fixed per piece: {r['fixed_per_piece']:,.2f}")
                if r["fixed_order"]:
                    st.markdown(f"- fixed per order: {r['fixed_order']:,.2f}")
                for ln in r["surcharge_lines"]:
                    st.markdown(f"- extra: {ln}")

    if bad:
        st.subheader("Not available for this order")
        st.dataframe(pd.DataFrame([{"Courier": r["name"], "Why": r["reason"]} for r in bad]),
                     hide_index=True, use_container_width=True)


# ---------------- edit / add
with tab_edit:
    st.write("Add or edit a courier or a vendor. Vendor = per-trip pricing per governorate; courier = per-piece pricing.")
    sel = st.selectbox("Entry", list(couriers.keys()) + [NEW])
    is_new = sel == NEW

    if is_new:
        cur = dict(name="", type="courier", enabled=True, notes="")
    else:
        cur = copy.deepcopy(couriers[sel])

    kind = st.radio("Type", ["courier", "vendor"],
                    index=0 if cur.get("type", "courier") == "courier" else 1,
                    format_func=lambda k: "شركة شحن (Courier)" if k == "courier" else "فيندور (Vendor)",
                    horizontal=True)

    tdf = gdf = sdf = None
    trip_type = None
    has_limit = limit = mode = thr = perkg = fpp = fpo = None

    with st.form("edit_form"):
        name = st.text_input("Name", value=cur.get("name", ""))
        enabled = st.checkbox("Included in comparisons", value=cur.get("enabled", True))
        notes = st.text_area("Notes", value=cur.get("notes", ""))

        if kind == "vendor":
            # ---- Vendor: full grid (as before)
            st.subheader("Vendor — trip cost and customer limit per governorate")
            st.caption("Trip cost is charged once per trip. Empty trip cost = not served. "
                       "Empty max customers = no limit.")
            existing = cur.get("trip_costs") or {}
            gov_list = sorted(set(EGYPT_GOVS + list(existing.keys())))
            tdf = pd.DataFrame(
                [{"Governorate": g,
                  "Trip cost (EGP)": (existing.get(g) or {}).get("trip_cost"),
                  "Max customers": (existing.get(g) or {}).get("max_customers"),
                  "Extra fee per extra customer (EGP)": (existing.get(g) or {}).get("extra_customer_fee")}
                 for g in gov_list],
                columns=["Governorate", "Trip cost (EGP)", "Max customers", "Extra fee per extra customer (EGP)"]
            )
            tdf = st.data_editor(
                tdf, num_rows="dynamic", use_container_width=True,
                key=f"trip_{sel}_{st.session_state.get('ver',0)}",
                column_config={
                    "Governorate": st.column_config.TextColumn("Governorate"),
                    "Trip cost (EGP)": st.column_config.NumberColumn("Trip cost (EGP)", min_value=0.0),
                    "Max customers": st.column_config.NumberColumn("Max customers", min_value=0),
                    "Extra fee per extra customer (EGP)": st.column_config.NumberColumn("Extra fee per extra customer (EGP)", min_value=0.0),
                })
            trip_type = st.selectbox("Trip type", TRIP_TYPES,
                                     index=TRIP_TYPES.index(cur.get("trip_type")) if cur.get("trip_type") in TRIP_TYPES else 0)
        else:
            # ---- Courier: weight rules + COD + governorate selector + grid
            st.subheader("Weight rules (per piece)")
            w1, w2 = st.columns(2)
            has_limit = w1.checkbox("Not available for heavy pieces", value=bool(cur.get("max_weight_exclusive")))
            limit = w1.number_input("Not available at or above (kg)", min_value=0.0,
                                    value=float(cur.get("max_weight_exclusive") or 20.0), step=0.5)
            modes = ["flat", "per_kg", "waybill", "blocked"]
            labels = {"flat": "Flat price", "per_kg": "Extra per kg above threshold",
                      "waybill": "New waybill every N kg", "blocked": "Blocked above threshold"}
            mode = w2.radio("Weight rule", modes,
                            index=modes.index(cur.get("over_mode", "flat")),
                            format_func=lambda m: labels[m])
            thr = w2.number_input("Threshold / kg per waybill", min_value=0.0,
                                  value=float(cur.get("over_threshold_kg") or 0.0), step=0.5)
            perkg = w2.number_input("Extra kg price (EGP)", min_value=0.0,
                                    value=float(cur.get("over_price_per_kg") or 0.0), step=0.5)
            f1, f2 = st.columns(2)
            fpp = f1.number_input("Fixed fee per piece (EGP)", value=float(cur.get("fixed_per_piece") or 0.0), step=1.0)
            fpo = f2.number_input("Fixed fee per order (EGP)", value=float(cur.get("fixed_per_order") or 0.0), step=1.0)

            st.subheader("Extra fees by order value (COD)")
            sdf = pd.DataFrame(cur.get("surcharges") or [], columns=["min_order_value", "percent", "fixed", "apply_on"])
            sdf = st.data_editor(sdf, num_rows="dynamic", use_container_width=True,
                                 key=f"sur_{sel}_{st.session_state.get('ver',0)}",
                                 column_config={
                                     "min_order_value": st.column_config.NumberColumn("Order value above (EGP)", min_value=0.0),
                                     "percent": st.column_config.NumberColumn("Percent (%)", min_value=0.0),
                                     "fixed": st.column_config.NumberColumn("Fixed (EGP)", min_value=0.0),
                                     "apply_on": st.column_config.SelectboxColumn("Apply to", options=["whole", "excess"])})

            st.subheader("Price per piece by governorate and weight band")
            st.caption("اختار المحافظات من القائمة، أو ضيف محافظة جديدة في الخانة اللي تحت.")
            existing_prices = cur.get("prices") or {}
            all_govs_courier = sorted(set(EGYPT_GOVS + list(existing_prices.keys())))
            selected_govs = st.multiselect(
                "المحافظات اللي عايز تضيفها/تعدلها",
                all_govs_courier,
                default=[g for g in all_govs_courier if g in existing_prices],
                key=f"cgov_sel_{sel}_{st.session_state.get('ver',0)}",
            )
            new_gov_courier = st.text_input(
                "أو ضيف محافظة جديدة (اكتب اسمها)",
                key=f"cnew_gov_{sel}_{st.session_state.get('ver',0)}",
            ).strip()
            if new_gov_courier and new_gov_courier not in selected_govs:
                selected_govs = selected_govs + [new_gov_courier]

            if not selected_govs:
                st.info("اختار محافظة واحدة على الأقل أو ضيف محافظة جديدة.")
                gdf = pd.DataFrame(columns=["Governorate"] + BANDS)
            else:
                gdf = pd.DataFrame(
                    [{"Governorate": g, **{b: (existing_prices.get(g) or {}).get(b) for b in BANDS}}
                     for g in selected_govs],
                    columns=["Governorate"] + BANDS
                )
                gdf = st.data_editor(gdf, num_rows="dynamic", use_container_width=True,
                                     key=f"grid_{sel}_{st.session_state.get('ver',0)}",
                                     column_config={"Governorate": st.column_config.TextColumn("Governorate"),
                                                    **{b: st.column_config.NumberColumn(b, min_value=0.0) for b in BANDS}})

        submitted = st.form_submit_button("Save")

    if submitted:
        nm = name.strip()
        others = [n for n in couriers if n != (None if is_new else sel)]
        if not nm:
            st.error("Give a name.")
        elif nm in others:
            st.error("Name already exists.")
        else:
            if kind == "vendor":
                trip_costs = {}
                if tdf is not None:
                    for _, r in tdf.iterrows():
                        g = str(r.get("Governorate") or "").strip()
                        if not g or g.lower() == "nan":
                            continue
                        tc = r.get("Trip cost (EGP)")
                        if pd.isna(tc):
                            continue
                        mx = r.get("Max customers")
                        ex = r.get("Extra fee per extra customer (EGP)")
                        trip_costs[g] = {
                            "trip_cost": float(tc),
                            "max_customers": (int(mx) if pd.notna(mx) else None),
                            "extra_customer_fee": (float(ex) if pd.notna(ex) else 0.0),
                        }
                new = dict(name=nm, type="vendor", enabled=enabled, notes=notes,
                           trip_costs=trip_costs, trip_type=trip_type)
            else:
                prices = {}
                if gdf is not None and not gdf.empty:
                    for _, r in gdf.iterrows():
                        g = str(r.get("Governorate") or "").strip()
                        if not g or g.lower() == "nan":
                            continue
                        prices[g] = {b: (None if pd.isna(r[b]) else float(r[b])) for b in BANDS}
                sur = []
                if sdf is not None:
                    for _, r in sdf.iterrows():
                        if pd.isna(r.get("min_order_value")) and pd.isna(r.get("percent")) and pd.isna(r.get("fixed")):
                            continue
                        sur.append({"min_order_value": 0.0 if pd.isna(r.get("min_order_value")) else float(r["min_order_value"]),
                                    "percent": 0.0 if pd.isna(r.get("percent")) else float(r["percent"]),
                                    "fixed": 0.0 if pd.isna(r.get("fixed")) else float(r["fixed"]),
                                    "apply_on": r.get("apply_on") if r.get("apply_on") in ("whole", "excess") else "whole"})
                new = dict(name=nm, type="courier", enabled=enabled, notes=notes, prices=prices,
                           max_weight_exclusive=float(limit) if has_limit else None,
                           over_mode=mode, over_threshold_kg=float(thr or 0), over_price_per_kg=float(perkg or 0),
                           fixed_per_piece=float(fpp or 0), fixed_per_order=float(fpo or 0), surcharges=sur)
            if not is_new and nm != sel:
                couriers.pop(sel, None)
            couriers[nm] = new
            persist()
            flash(f"Saved {nm}.")
            st.rerun()

    if not is_new:
        d1, d2 = st.columns(2)
        if d1.button("Duplicate this entry"):
            c2_ = copy.deepcopy(couriers[sel])
            c2_["name"] = sel + " (copy)"
            couriers[c2_["name"]] = c2_
            persist()
            st.rerun()
        if d2.checkbox(f"Confirm deleting {sel}") and d2.button("Delete"):
            couriers.pop(sel, None)
            persist()
            st.rerun()


# ---------------- old data analysis
with tab_old:
    st.write("ارفع ملف الأوردرات القديمة (Excel أو CSV) بنفس أسماء الأعمدة.")
    st.caption("أرامكس وأوبر يُحسبان كوريير (per-piece). أي شركة قديمة تانية = فيندور "
               "(وزن إجمالي + 15 كجم ثابتة لكل نقلة).")
    up = st.file_uploader("Old data file", type=["xlsx", "xls", "csv"], key="old_data")
    scenarios = st.multiselect(
        "نسبة اللي الشركة بتتحمله من سعر الأوردر",
        [0.009, 0.008, 0.003],
        default=[0.009, 0.008, 0.003],
        format_func=lambda x: f"{x*100:.1f}%",
    )
    if up is not None:
        try:
            if up.name.endswith(".csv"):
                odf = pd.read_csv(up)
            else:
                odf = pd.read_excel(up, sheet_name=0)
            result, detail, zone_df = engine.analyze_old_data(couriers, odf, tuple(scenarios) or (0.009,))

            if result.empty:
                st.warning("الملف فاضي أو الأعمدة مش مطابقة.")
            else:
                st.subheader("📊 ملخص التوفير لكل محافظة × سيناريو")
                st.dataframe(result, hide_index=True, use_container_width=True)

                totals = result[result["State"] == "Grand Total"]
                if not totals.empty:
                    best = totals.sort_values("Cost saving (EGP)", ascending=False).iloc[0]
                    st.metric(
                        "أفضل توفير إجمالي (من التكلفة القديمة)",
                        f"{best['Cost saving (EGP)']:,.0f} EGP",
                        f"سيناريو {best['Scenario']} — {best['Cost saving %']:.1f}% من إجمالي التكلفة القديمة",
                    )
                    st.caption(
                        f"توفير على الشركة: {best['Saving']:,.0f} EGP "
                        f"({best['Saving % (on company)']:.1f}% من اللي الشركة كانت بتتحمله)"
                    )

                st.download_button(
                    "Download summary (CSV)",
                    result.to_csv(index=False),
                    file_name="savings_by_governorate.csv")

                if not zone_df.empty:
                    st.divider()
                    st.subheader("🗺️ ملخص الـ Zone — العميل هيتحمل كام في المتوسط")
                    st.caption("متوسط تحمل العميل لكل Zone (مش محافظة).")
                    st.dataframe(zone_df, hide_index=True, use_container_width=True)
                    st.download_button(
                        "Download Zone summary (CSV)",
                        zone_df.to_csv(index=False),
                        file_name="savings_by_zone.csv")

                st.divider()
                with st.expander("🔍 عرض التفاصيل الكاملة (كل أوردر + الشركة الفايزة)"):
                    if detail.empty:
                        st.info("مفيش تفاصيل متاحة.")
                    else:
                        st.dataframe(detail, hide_index=True, use_container_width=True)
                        st.download_button(
                            "Download details (CSV)",
                            detail.to_csv(index=False),
                            file_name="savings_details.csv")
        except Exception as e:
            st.error(f"خطأ في قراءة الملف: {e}")


# ---------------- help
with tab_help:
    st.markdown("""
**Courier (شركة شحن):** per-piece pricing. Bosta = new waybill every 20 kg; Bolesa = first 5 kg then +4 EGP/kg;
ARRIVE / J&T max 5 kg per piece; Aramex = flat average per region+band.
في قسم Price per piece: اختار المحافظات من الـ multiselect، أو ضيف محافظة جديدة في الـ text input.

**Vendor (فيندور):** per-trip pricing. grid كامل لكل المحافظات: Trip cost (فاضي = مش متاح),
Max customers (فاضي = مفيش حد), Extra fee per extra customer. `trip_type` = دبابة أو نقل.
الـ Calculator بيحسب نقلة واحدة مهما كان الوزن.

**Old data analysis:** يرفع ملف الأوردرات القديمة. لكل أوردر:
- **أرامكس وأوبر** → كوريير (per-piece).
- **أي شركة قديمة تانية** → فيندور (وزن إجمالي + 15 كجم ثابتة لكل نقلة).
- المقارنة العادلة: `min(القديمة, الجديدة)` — لو القديمة أرخص تفضل (`Best option = "Old (keep)"`).
- سيناريوهات 0.9% / 0.8% / 0.3% لنسبة اللي الشركة بتتحمله من سعر الأوردر.
- الملخص فيه: `Cost saving (EGP)` + `Cost saving %` (من إجمالي التكلفة القديمة)،
  و `Saving` + `Saving % (on company)`، و `Avg customer pays (per order)` + `Customer pays %`.
- **ملخص الـ Zone** منفصل: متوسط تحمل العميل لكل Zone (Cairo & Giza 20 / delta & Alex 20 / Sohag / Aswan).
- التفاصيل مخفية ورا زرار.

**Removed:** Forward Delivery, Ober, Tarek Sami (vendor), ARAMEX New.
""")

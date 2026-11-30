import copy, json, os
import pandas as pd
import streamlit as st

import engine

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_FILE = os.path.join(APP_DIR, "default_couriers.json")
SAVE_FILE = os.path.join(APP_DIR, "couriers.json")
BANDS = engine.BANDS
NEW = "➕ New courier"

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
        st.warning("Could not save couriers.json; use the JSON download in the sidebar.")


if "couriers" not in st.session_state:
    st.session_state["couriers"] = load_couriers()
couriers = st.session_state["couriers"]


def all_governorates():
    s = set()
    for c in couriers.values():
        s.update(c.get("prices", {}).keys())
    return sorted(s)


def flash(msg):
    st.session_state["flash"] = msg


# ---------------- sidebar
with st.sidebar:
    st.header("Couriers in the comparison")
    for name, c in couriers.items():
        c["enabled"] = st.checkbox(name, value=c.get("enabled", True), key="en_" + name)
    st.caption("Untick to exclude. طارق سامي وأرامكس نيو مش موجودين خالص.")
    st.divider()
    st.download_button("Download prices (JSON)", json.dumps(couriers, indent=1, ensure_ascii=False), file_name="couriers.json")
    up = st.file_uploader("Load prices (JSON)", type=["json"])
    if up is not None and st.button("Apply uploaded prices"):
        try:
            st.session_state["couriers"] = json.load(up)
            persist()
            st.rerun()
        except ValueError:
            st.error("Not a valid prices JSON.")
    if st.checkbox("Reset everything to default prices"):
        if st.button("Reset to defaults"):
            st.session_state["couriers"] = load_defaults()
            persist()
            st.rerun()

if st.session_state.get("flash"):
    st.success(st.session_state.pop("flash"))

st.title("📦 Shipping calculator — أسعار الشركات الجديدة والقديمة")
tab_calc, tab_edit, tab_help = st.tabs(["Calculator", "Edit / add couriers", "Help"])


# ---------------- calculator
with tab_calc:
    govs = all_governorates()
    c1, c2 = st.columns(2)
    gov = c1.selectbox("Governorate", govs, index=govs.index("Cairo") if "Cairo" in govs else 0)
    value = c2.number_input("Order value to collect (EGP)", min_value=0.0, value=500.0, step=100.0)

    st.subheader("أوزان البيسات (كل بيسة على حدة)")
    n_pieces = st.number_input("عدد البيسات", min_value=1, max_value=50, value=1, step=1)
    weights = []
    cols = st.columns(min(int(n_pieces), 5))
    for i in range(int(n_pieces)):
        w = cols[i % len(cols)].number_input(f"وزن البيسة {i+1} (كجم)", min_value=0.1, value=1.0, step=0.5, key=f"w{i}")
        weights.append(float(w))
    st.caption(f"{len(weights)} بيسة: " + ", ".join(f"{w:.2f} kg" for w in weights) + f"  |  الإجمالي {sum(weights):.2f} kg")

    ok, bad = engine.compare(couriers, gov, weights, value)

    if not ok:
        st.error("مفيش شركة متاحة للأوردر ده.")
    else:
        m1, m2 = st.columns(2)
        m1.metric("الأرخص", ok[0]["name"], f"EGP {ok[0]['total']:,.2f}")
        if len(ok) > 1:
            m2.metric("التاني", ok[1]["name"], f"+EGP {ok[1]['total'] - ok[0]['total']:,.2f}", delta_color="inverse")

        rows = []
        best = ok[0]["total"]
        for i, r in enumerate(ok, 1):
            wt = sum(p["weight"] for p in r["pieces"])
            rows.append({
                "Rank": i, "Courier": r["name"],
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
                st.markdown(f"**{r['name']}**: total EGP {r['total']:,.2f}")
                for i, p in enumerate(r["pieces"], 1):
                    st.markdown(f"- بيسة {i} ({p['weight']:.2f} kg, band {p['band']}): {p['text']} = {p['fee']:,.2f}")
                if r["fixed_per_piece"]:
                    st.markdown(f"- fixed per piece: {r['fixed_per_piece']:,.2f}")
                if r["fixed_order"]:
                    st.markdown(f"- fixed per order: {r['fixed_order']:,.2f}")
                for ln in r["surcharge_lines"]:
                    st.markdown(f"- COD: {ln}")
                if not r["surcharge_lines"] and not r["fixed_per_piece"] and not r["fixed_order"]:
                    st.markdown("- no extra fee")

    if bad:
        st.subheader("Not available for this order")
        st.dataframe(pd.DataFrame([{"Courier": r["name"], "Why": r["reason"]} for r in bad]), hide_index=True, use_container_width=True)


# ---------------- edit / add
with tab_edit:
    st.write("عدّل أسعار أي شركة أو ضيف شركة جديدة. خلي الخلية فاضية لو الشركة مش بتخدم المحافظة/الوزن ده.")
    sel = st.selectbox("Courier", list(couriers.keys()) + [NEW])
    is_new = sel == NEW
    if is_new:
        cur = dict(name="", enabled=True, notes="", prices={g: {b: None for b in BANDS} for g in all_governorates()},
                   max_weight_exclusive=None, over_mode="flat", over_threshold_kg=0, over_price_per_kg=0,
                   fixed_per_piece=0, fixed_per_order=0, surcharges=[])
    else:
        cur = copy.deepcopy(couriers[sel])

    with st.form("edit_form"):
        name = st.text_input("Courier name", value=cur["name"])
        enabled = st.checkbox("Included in comparisons", value=cur.get("enabled", True))
        notes = st.text_area("Notes", value=cur.get("notes", ""))

        st.subheader("Weight rules (per piece)")
        w1, w2 = st.columns(2)
        has_limit = w1.checkbox("Not available for heavy pieces", value=bool(cur.get("max_weight_exclusive")))
        limit = w1.number_input("Not available at or above (kg)", min_value=0.0,
                                value=float(cur.get("max_weight_exclusive") or 20.0), step=0.5)
        modes = ["flat", "per_kg", "waybill", "blocked"]
        labels = {"flat": "Flat price", "per_kg": "Extra price per kg above threshold",
                  "waybill": "New waybill every N kg", "blocked": "Blocked above threshold"}
        mode = w2.radio("Weight rule", modes, index=modes.index(cur.get("over_mode", "flat")),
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
        gdf = pd.DataFrame([{"Governorate": g, **{b: (row or {}).get(b) for b in BANDS}}
                            for g, row in cur.get("prices", {}).items()], columns=["Governorate"] + BANDS)
        gdf = st.data_editor(gdf, num_rows="dynamic", use_container_width=True,
                             key=f"grid_{sel}_{st.session_state.get('ver',0)}",
                             column_config={"Governorate": st.column_config.TextColumn("Governorate"),
                                            **{b: st.column_config.NumberColumn(b, min_value=0.0) for b in BANDS}})
        submitted = st.form_submit_button("Save courier")

    if submitted:
        nm = name.strip()
        others = [n for n in couriers if n != (None if is_new else sel)]
        if not nm:
            st.error("Give the courier a name.")
        elif nm in others:
            st.error("Name already exists.")
        else:
            prices = {}
            for _, r in gdf.iterrows():
                g = str(r.get("Governorate") or "").strip()
                if not g or g.lower() == "nan":
                    continue
                prices[g] = {b: (None if pd.isna(r[b]) else float(r[b])) for b in BANDS}
            sur = []
            for _, r in sdf.iterrows():
                if pd.isna(r.get("min_order_value")) and pd.isna(r.get("percent")) and pd.isna(r.get("fixed")):
                    continue
                sur.append({"min_order_value": 0.0 if pd.isna(r.get("min_order_value")) else float(r["min_order_value"]),
                            "percent": 0.0 if pd.isna(r.get("percent")) else float(r["percent"]),
                            "fixed": 0.0 if pd.isna(r.get("fixed")) else float(r["fixed"]),
                            "apply_on": r.get("apply_on") if r.get("apply_on") in ("whole", "excess") else "whole"})
            new = dict(name=nm, enabled=enabled, notes=notes, prices=prices,
                       max_weight_exclusive=float(limit) if has_limit else None,
                       over_mode=mode, over_threshold_kg=float(thr), over_price_per_kg=float(perkg),
                       fixed_per_piece=float(fpp), fixed_per_order=float(fpo), surcharges=sur)
            if not is_new and nm != sel:
                couriers.pop(sel, None)
            couriers[nm] = new
            persist()
            flash(f"Saved {nm}.")
            st.rerun()

    if not is_new:
        d1, d2 = st.columns(2)
        if d1.button("Duplicate this courier"):
            c2_ = copy.deepcopy(couriers[sel])
            c2_["name"] = sel + " (copy)"
            couriers[c2_["name"]] = c2_
            persist()
            flash(f"Created {c2_['name']}.")
            st.rerun()
        if d2.checkbox(f"Confirm deleting {sel}") and d2.button("Delete this courier"):
            couriers.pop(sel, None)
            persist()
            flash(f"Deleted {sel}.")
            st.rerun()


# ---------------- help
with tab_help:
    st.markdown("""
**كيف يُحسب السعر (لكل بيسة):**
- **Bosta (بوسطة):** أول 20 كجم = بوليصة واحدة، وبعد كده بوليصة جديدة لكل 20 كجم أو جزء منها. مثال: 25 كجم = 2 بوليصات × سعر الباند.
- **Bolesa (بوليصا):** أول 5 كجم = سعر الباند، وبعد كده +4 ج لكل كجم زيادة. مثال: 8 كجم = سعر + (3×4).
- **ARRIVE / J&T:** حد أقصى 5 كجم للبيسة. لو أي بيسة > 5 كجم → الشركة مش متاحة للأوردر كله.
- **Forward Delivery / Ober / Aramex:** سعر ثابت حسب المنطقة (flat).

**الوزن:** أنت بتحط وزن كل بيسة بنفسك. المجموع = مجموع أسعار البيسات.

**COD:** بوسطة (>3000 1% / 4000–10000 0.5% / >10000 1.5%)، ARRIVE (>5000 1%)، J&T (>2000 1%).

**طارق سامي** (فيندور أرامكس) و **أرامكس نيو** مش موجودين خالص.
""")
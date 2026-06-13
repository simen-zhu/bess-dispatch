"""
费率引擎 v0.1 — PG&E B19S + Ava Bright Choice (Winter)
数据来源: 真实账单 2025/10/29 - 2025/11/30 (33天)
目标: 用费率参数从用电数据复算账单, 验证误差 < 0.1%
"""
import pandas as pd

# ============================================================
# 第1步: 账单第3页的33天逐日数据 (off_peak_kwh, peak_kwh)
# ============================================================
DAILY = [
    ("2025-10-29", 4590.16, 1232.56), ("2025-10-30", 4473.12, 1176.64),
    ("2025-10-31", 4486.48, 1161.44), ("2025-11-01", 4421.28, 1178.40),
    ("2025-11-02", 4816.40, 1187.44), ("2025-11-03", 4543.76, 1151.36),
    ("2025-11-04", 4643.52, 1242.80), ("2025-11-05", 4817.60, 1219.92),
    ("2025-11-06", 4849.60, 1193.36), ("2025-11-07", 4873.60, 1303.68),
    ("2025-11-08", 4875.52, 1329.44), ("2025-11-09", 5039.76, 1346.40),
    ("2025-11-10", 5120.24, 1332.00), ("2025-11-11", 4906.64, 1231.92),
    ("2025-11-12", 4930.24, 1293.60), ("2025-11-13", 4956.08, 1234.48),
    ("2025-11-14", 4708.00, 1152.24), ("2025-11-15", 4694.40, 1150.80),
    ("2025-11-16", 4795.28, 1181.52), ("2025-11-17", 4730.80, 1168.00),
    ("2025-11-18", 4906.56, 1186.00), ("2025-11-19", 5005.52, 1208.56),
    ("2025-11-20", 4827.76, 1155.20), ("2025-11-21", 4987.12, 1236.00),
    ("2025-11-22", 5028.16, 1222.96), ("2025-11-23", 5143.84, 1228.32),
    ("2025-11-24", 5035.76, 1107.04), ("2025-11-25", 4513.12, 1167.84),
    ("2025-11-26", 4518.96, 1133.60), ("2025-11-27", 4536.32, 1111.92),
    ("2025-11-28", 4526.00, 1075.04), ("2025-11-29", 4615.04, 1087.28),
    ("2025-11-30", 4688.32, 1085.84),
]
df = pd.DataFrame(DAILY, columns=["date", "off_peak_kwh", "peak_kwh"])

# 账单上的"标准答案"
BILL = {
    "days": 33,
    "peak_kwh": 39473.60, "off_peak_kwh": 157604.96, "total_kwh": 197078.56,
    "max_demand_kw": 322.88,        # 非重合最大需量 (任意时段)
    "max_peak_demand_kw": 318.08,   # 峰时段(4-9pm)最大需量
    "pge_total": 15866.65, "ava_total": 27353.92,
}

# ============================================================
# 费率表 (全部来自账单, 冬季)
# ============================================================
PGE_RATES = {
    "customer_charge_per_day": 11.65358,
    "demand_max_peak": 3.20,      # $/kW, 峰时需量
    "demand_max": 39.22,          # $/kW, 非重合需量
    "energy_peak": 0.18454,       # $/kWh
    "energy_off_peak": 0.12677,
    "pcia": -3531.65,             # 2021年份PCIA (暂作固定项, 实为per-kWh)
    "franchise_fee": 238.47,
    "uut_rate": 0.075,            # 奥克兰公用事业税
}
AVA_RATES = {
    "demand_max_peak_winter": 3.20,
    "energy_off_peak_winter": 0.10129,
    "energy_peak_winter": 0.15906,
    "pcia_credit": 3531.65,
    "franchise_fee_credit": -238.46,
    "bright_choice_discount": -1163.02,  # "比PG&E低5%"的折扣机制
    "uut_rate": 0.075,
    "energy_commission_tax": 59.12,
}

# ============================================================
# 第2步: 费率引擎 — 输入用电量, 输出账单
# ============================================================
def compute_pge_delivery(peak_kwh, off_peak_kwh, max_kw, max_peak_kw, days, r=PGE_RATES):
    """PG&E输配账单。关键发现: 奥克兰UUT税基不含franchise fee"""
    items = {}
    items["customer"] = days * r["customer_charge_per_day"]
    items["demand_peak"] = max_peak_kw * r["demand_max_peak"]
    items["demand_max"] = max_kw * r["demand_max"]
    items["energy_peak"] = peak_kwh * r["energy_peak"]
    items["energy_off_peak"] = off_peak_kwh * r["energy_off_peak"]
    # 发电抵扣: 客户从Ava买电, PG&E退回发电部分 = Ava的毛发电费
    gen_credit = -(max_peak_kw * AVA_RATES["demand_max_peak_winter"]
                   + peak_kwh * AVA_RATES["energy_peak_winter"]
                   + off_peak_kwh * AVA_RATES["energy_off_peak_winter"])
    items["generation_credit"] = round(gen_credit, 2)
    items["pcia"] = r["pcia"]
    tax_base = sum(items.values())            # 不含franchise fee
    items["franchise_fee"] = r["franchise_fee"]
    items["uut"] = round(tax_base * r["uut_rate"], 2)
    return items, round(sum(items.values()), 2)

def compute_ava_generation(peak_kwh, off_peak_kwh, max_peak_kw, r=AVA_RATES):
    """Ava发电账单 (Bright Choice冬季)"""
    items = {}
    items["demand_peak"] = max_peak_kw * r["demand_max_peak_winter"]
    items["energy_off_peak"] = off_peak_kwh * r["energy_off_peak_winter"]
    items["energy_peak"] = peak_kwh * r["energy_peak_winter"]
    items["pcia"] = r["pcia_credit"]
    items["franchise_credit"] = r["franchise_fee_credit"]
    items["bright_choice"] = r["bright_choice_discount"]
    net = sum(items.values())
    items["uut"] = round(net * r["uut_rate"], 2)
    items["ect"] = r["energy_commission_tax"]
    return items, round(sum(items.values()), 2)

# ============================================================
# 第3步: 对账
# ============================================================
if __name__ == "__main__":
    print("=" * 62)
    print("步骤1: 验证33天逐日数据录入")
    print("=" * 62)
    sp, so = df.peak_kwh.sum(), df.off_peak_kwh.sum()
    print(f"  逐日峰时加总: {sp:>12,.2f}  账单: {BILL['peak_kwh']:>12,.2f}  "
          f"差异: {sp - BILL['peak_kwh']:+.2f}")
    print(f"  逐日谷时加总: {so:>12,.2f}  账单: {BILL['off_peak_kwh']:>12,.2f}  "
          f"差异: {so - BILL['off_peak_kwh']:+.2f}")

    print()
    print("=" * 62)
    print("步骤2+3: 费率引擎复算 vs 真实账单")
    print("=" * 62)
    pge_items, pge_total = compute_pge_delivery(
        BILL["peak_kwh"], BILL["off_peak_kwh"],
        BILL["max_demand_kw"], BILL["max_peak_demand_kw"], BILL["days"])
    print("\n  [PG&E Delivery 输配费]")
    for k, v in pge_items.items():
        print(f"    {k:<20}{v:>12,.2f}")
    err_p = pge_total - BILL["pge_total"]
    print(f"    {'复算合计':<18}{pge_total:>12,.2f}")
    print(f"    {'账单实际':<18}{BILL['pge_total']:>12,.2f}   误差: {err_p:+.2f} "
          f"({err_p / BILL['pge_total'] * 100:+.4f}%)")

    ava_items, ava_total = compute_ava_generation(
        BILL["peak_kwh"], BILL["off_peak_kwh"], BILL["max_peak_demand_kw"])
    print("\n  [Ava Generation 发电费]")
    for k, v in ava_items.items():
        print(f"    {k:<20}{v:>12,.2f}")
    err_a = ava_total - BILL["ava_total"]
    print(f"    {'复算合计':<18}{ava_total:>12,.2f}")
    print(f"    {'账单实际':<18}{BILL['ava_total']:>12,.2f}   误差: {err_a:+.2f} "
          f"({err_a / BILL['ava_total'] * 100:+.4f}%)")

    grand = pge_total + ava_total
    real = BILL["pge_total"] + BILL["ava_total"]
    print(f"\n  本期电费合计: 复算 ${grand:,.2f} vs 实际 ${real:,.2f} "
          f"(误差 {(grand - real) / real * 100:+.4f}%)")

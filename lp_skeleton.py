"""
LP调度优化 v0.4 — ComStock Warehouse 真实负荷 (33天)
数据: NREL ComStock 2024, CA Warehouse, 2018-10-29 ~ 2018-11-30
缩放: 1) 按账单总用电量 197,078.56 kWh 等比缩放
      2) 削顶至 322.88 kW 并将削掉的能量按 headroom 比例回填,
         保证总 kWh 不变、最大需量对齐账单
整合: LP优化后的净负荷通过 rate_engine 完整重算账单,
      确保发电抵扣/PCIA/UUT等联动项准确
"""
import pulp
import numpy as np
import pandas as pd
from rate_engine import (compute_pge_delivery, compute_ava_generation,
                         BILL, PGE_RATES, AVA_RATES)

# ============================================================
# 第1步: 加载 ComStock warehouse 15分钟负荷
# ============================================================
CSV_PATH = "data/up00-ca-warehouse.csv"
df = pd.read_csv(CSV_PATH,
                 usecols=["timestamp", "out.electricity.total.energy_consumption.kwh"])
df["timestamp"] = pd.to_datetime(df["timestamp"])
df["kw_raw"] = df["out.electricity.total.energy_consumption.kwh"] / 0.25

# 账单期间: 2018-10-29 ~ 2018-11-30 (33天, 3168个15分钟步)
START = pd.Timestamp("2018-10-29 00:15:00")
END   = pd.Timestamp("2018-12-01 00:00:00")
bill_period = df[(df.timestamp >= START) & (df.timestamp <= END)].copy()
assert len(bill_period) == 33 * 96, f"Expected 3168 steps, got {len(bill_period)}"

# ---- 缩放 + 削顶 ----
BILL_TOTAL_KWH = 197_078.56
BILL_MAX_KW    = 322.88

raw_total_kwh = bill_period["out.electricity.total.energy_consumption.kwh"].sum()
SCALE = BILL_TOTAL_KWH / raw_total_kwh
load_scaled = (bill_period["kw_raw"] * SCALE).values

# 削顶: 硬限 + 能量回填
clipped = np.minimum(load_scaled, BILL_MAX_KW)
headroom = BILL_MAX_KW - clipped
energy_lost_kwh = (load_scaled.sum() - clipped.sum()) * 0.25
ratio = energy_lost_kwh / (headroom.sum() * 0.25)
load = clipped + headroom * ratio          # 总kWh守恒, max不超限

hour_of_day = bill_period.timestamp.dt.hour.values
STEPS = len(load)
DT = 0.25

print(f"ComStock Warehouse 负荷 (缩放+削顶)")
print(f"  时间步: {STEPS} ({STEPS // 96} 天)")
print(f"  均值: {load.mean():.1f} kW,  峰值: {load.max():.2f} kW")
print(f"  总用电: {load.sum() * DT:,.0f} kWh (账单: {BILL_TOTAL_KWH:,.0f})")

# ============================================================
# 第2步: 综合电价 (PG&E delivery + Ava generation)
# ============================================================
PEAK_RATE = 0.18454 + 0.15906   # $/kWh, 4-9pm
OFF_RATE  = 0.12677 + 0.10129   # $/kWh
is_peak = (hour_of_day >= 16) & (hour_of_day < 21)
price = np.where(is_peak, PEAK_RATE, OFF_RATE)

NC_DEMAND = 39.22              # $/kW·月, 非重合需量 (全时段)
PK_DEMAND = 3.20 + 3.20       # $/kW·月, 峰时需量 (PG&E + Ava)

# ============================================================
# 第3步: 电池参数
# ============================================================
CAP, PWR, EFF = 400.0, 150.0, 0.92  # kWh, kW, 往返效率

# ============================================================
# 第4步: LP建模 (33天, 需量费为月度共享)
# ============================================================
m = pulp.LpProblem("bess_dispatch_33d", pulp.LpMinimize)
ch  = [pulp.LpVariable(f"ch_{t}",  0, PWR) for t in range(STEPS)]
dis = [pulp.LpVariable(f"dis_{t}", 0, PWR) for t in range(STEPS)]
soc = [pulp.LpVariable(f"soc_{t}", 0, CAP) for t in range(STEPS + 1)]
D_nc = pulp.LpVariable("D_nc", 0)   # 非重合需量 (全月最大)
D_pk = pulp.LpVariable("D_pk", 0)   # 峰时需量 (全月最大)

# 目标: 能量费 + 需量费
m += (pulp.lpSum((load[t] - dis[t] + ch[t]) * price[t] * DT
                 for t in range(STEPS))
      + NC_DEMAND * D_nc + PK_DEMAND * D_pk)

# 初末SOC平衡
m += soc[0] == CAP * 0.5
m += soc[STEPS] == CAP * 0.5

for t in range(STEPS):
    net = load[t] - dis[t] + ch[t]
    m += net >= 0                          # 不向电网倒送
    m += D_nc >= net                       # 非重合需量线性化
    if is_peak[t]:
        m += D_pk >= net                   # 峰时需量线性化
    m += soc[t + 1] == soc[t] + (ch[t] * EFF - dis[t]) * DT

print(f"\nLP变量: {len(m.variables())}  约束: {len(m.constraints)}")
print("求解中...")
m.solve(pulp.PULP_CBC_CMD(msg=0))

# ============================================================
# 第5步: 从LP净负荷提取参数, 用rate_engine完整重算账单
# ============================================================
net = np.array([load[t] - dis[t].value() + ch[t].value()
                for t in range(STEPS)])

# 从优化后净负荷提取账单输入
opt_peak_kwh    = net[is_peak].sum() * DT
opt_offpeak_kwh = net[~is_peak].sum() * DT
opt_D_nc        = D_nc.value()
opt_D_pk        = D_pk.value()

print(f"\n{'='*62}")
print(f"求解状态: {pulp.LpStatus[m.status]}")
print(f"{'='*62}")

# ---- LP调度摘要 ----
print(f"\n  [LP调度摘要]")
print(f"  非重合需量: {load.max():.1f} -> {opt_D_nc:.1f} kW "
      f"(削减 {load.max() - opt_D_nc:.1f} kW)")
print(f"  峰时需量:   {load[is_peak].max():.1f} -> {opt_D_pk:.1f} kW "
      f"(削减 {load[is_peak].max() - opt_D_pk:.1f} kW)")
print(f"  峰时kWh:    {load[is_peak].sum()*DT:,.1f} -> {opt_peak_kwh:,.1f}")
print(f"  谷时kWh:    {load[~is_peak].sum()*DT:,.1f} -> {opt_offpeak_kwh:,.1f}")

# ---- 基准账单: 用rate_engine的验证通过的真实账单值 ----
base_pge_items, base_pge = compute_pge_delivery(
    BILL["peak_kwh"], BILL["off_peak_kwh"],
    BILL["max_demand_kw"], BILL["max_peak_demand_kw"], BILL["days"])
base_ava_items, base_ava = compute_ava_generation(
    BILL["peak_kwh"], BILL["off_peak_kwh"], BILL["max_peak_demand_kw"])
base_total = base_pge + base_ava

# ---- 优化后账单: 用LP净负荷参数完整重算 ----
opt_pge_items, opt_pge = compute_pge_delivery(
    opt_peak_kwh, opt_offpeak_kwh,
    opt_D_nc, opt_D_pk, BILL["days"])
opt_ava_items, opt_ava = compute_ava_generation(
    opt_peak_kwh, opt_offpeak_kwh, opt_D_pk)
opt_total = opt_pge + opt_ava

# ---- 逐项对比 ----
print(f"\n  {'='*62}")
print(f"  {'rate_engine 完整账单对比':^58}")
print(f"  {'='*62}")

print(f"\n  [PG&E Delivery]")
print(f"  {'项目':<22}{'基准':>12}{'优化后':>12}{'变化':>12}")
print(f"  {'-'*58}")
for k in base_pge_items:
    b, o = base_pge_items[k], opt_pge_items[k]
    print(f"  {k:<22}{b:>12,.2f}{o:>12,.2f}{o-b:>+12,.2f}")
print(f"  {'-'*58}")
print(f"  {'小计':<22}{base_pge:>12,.2f}{opt_pge:>12,.2f}{opt_pge-base_pge:>+12,.2f}")

print(f"\n  [Ava Generation]")
print(f"  {'项目':<22}{'基准':>12}{'优化后':>12}{'变化':>12}")
print(f"  {'-'*58}")
for k in base_ava_items:
    b, o = base_ava_items[k], opt_ava_items[k]
    print(f"  {k:<22}{b:>12,.2f}{o:>12,.2f}{o-b:>+12,.2f}")
print(f"  {'-'*58}")
print(f"  {'小计':<22}{base_ava:>12,.2f}{opt_ava:>12,.2f}{opt_ava-base_ava:>+12,.2f}")

print(f"\n  {'='*62}")
savings = base_total - opt_total
print(f"  基准月账单 (rate_engine):    ${base_total:>12,.2f}")
print(f"  优化后月账单 (rate_engine):  ${opt_total:>12,.2f}")
print(f"  净节省:                      ${savings:>12,.2f}  "
      f"({savings / base_total * 100:.2f}%)")
print(f"  {'='*62}")

# BESS Dispatch Optimizer — C&I Demand Charge Case Study

A bottom-up battery energy storage (BESS) dispatch model grounded in a real PG&E B-19S + Ava Community Energy bill from an Oakland, CA industrial facility. Built as an end-to-end feasibility study: bill verification → load calibration → LP dispatch optimization → full tariff reconciliation.

---

## What This Does

**`rate_engine.py`** — Reproduces a real 33-day commercial electricity bill to near-cent accuracy, covering all line items: customer charge, non-coincident and peak demand charges, time-of-use energy charges, Generation Credit, PCIA, Franchise Fee Surcharge, and Oakland Utility Users' Tax (7.5%). Serves as a ground-truth billing function for pre/post-BESS comparison.

**`lp_skeleton.py`** — Linear program (PuLP + CBC) that optimizes BESS charge/discharge scheduling over the full 33-day billing period. Key design decisions:

- **Load data**: NREL ComStock 2024 CA Warehouse aggregate (15-min intervals), scaled to match the real bill's 197,078 kWh total consumption, then capped at the bill's 322.88 kW non-coincident peak via a headroom-proportional refill algorithm to preserve total energy.
- **Demand charge linearization**: auxiliary variable `D_nc ≥ net[t]` for all timesteps; `D_pk ≥ net[t]` for peak-window (4–9 PM) timesteps — standard LP technique for max() objectives.
- **Post-optimization billing**: LP net load is fed back through `rate_engine` for full bill recalculation, capturing all tariff interactions (demand charges, energy charges, generation credit, taxes).

---

## Facility Profile

| Parameter | Value |
|---|---|
| Utility | PG&E B-19S (Bus Med-High Use) + Ava Community Energy Bright Choice |
| Billing period | Oct 29 – Nov 30, 2025 (33 days) |
| Total consumption | 197,079 kWh |
| Max non-coincident demand | 322.88 kW |
| Max peak demand (4–9 PM) | 318.08 kW |
| Monthly bill | ~$43,220 |
| Demand charges | ~$13,680/mo (~32% of bill) |

---

## Key Rates (PG&E B-19S + Ava Bright Choice)

| Rate Component | Value |
|---|---|
| Non-coincident demand | $39.22/kW·mo |
| Peak demand (PG&E + Ava) | $6.40/kW·mo |
| Peak energy (4–9 PM) | ¢34.36/kWh |
| Off-peak energy | ¢22.81/kWh |
| Peak–off-peak spread | ¢11.55/kWh |

---

## Results (400 kWh / 150 kW LFP, 92% RTE)

| Metric | Value |
|---|---|
| Non-coincident demand reduction | 322.9 → 287.1 kW (−35.8 kW) |
| Peak demand reduction | 322.1 → 287.9 kW (−34.2 kW) |
| Monthly savings (rate_engine full recalc) | **$2,374** |
| Annualized savings | ~$28,500 |
| Savings as % of base bill | ~5.5% |

**LP simplified estimate vs. rate_engine recalculation**: simple spread × kWh arithmetic would show $2,921/mo — overstating by $547 (23%). The gap comes from the generation credit mechanic: arbitrage shifts kWh from peak to off-peak, but PG&E's generation credit is calculated on Ava's gross charges (which are higher for peak kWh), so shifting peak → off-peak reduces the credit, partially offsetting the savings.

---

## Data Sources

- **Load profile**: NREL ComStock 2024 Release 2, CA Warehouse aggregate  
  `s3://oedi-data-lake/nrel-pds-building-stock/.../by_state/upgrade=0/state=CA/up00-ca-warehouse.csv`  
  (public, ~12 MB; not committed — download separately)
- **Tariff rates**: PG&E B-19S Schedule, Ava Community Energy B19S-Bright Choice, verified against Nov 2025 bill

---

## Methodology Notes

**Load calibration**: ComStock CA Warehouse has peak/avg = 1.89 vs. this facility's 1.30. A two-step process is used: (1) scale by total kWh to match energy; (2) cap at the bill's 322.88 kW non-coincident peak and redistribute clipped energy proportionally into headroom. Only 159 of 3,168 timesteps (5%) exceed the cap; 0.71% of total energy is redistributed.

**Billing fidelity**: the `rate_engine` verifies against the actual bill to within $0.01. Notably, Oakland UUT (7.5%) applies to the bill subtotal *excluding* the Franchise Fee Surcharge — a non-obvious rule confirmed against the real bill.

**Model scope**: This is a static single-month dispatch model. Limitations include: no battery degradation curve, no demand response program revenues, single seasonal snapshot, and no 15-minute Green Button interval data to validate whether the actual demand peak falls within the peak-rate window.

---

## Setup

```bash
pip install pulp pandas numpy

# Download ComStock data (one-time, ~70 MB total for this analysis)
pip install awscli
aws s3 cp s3://oedi-data-lake/nrel-pds-building-stock/end-use-load-profiles-for-us-building-stock/2024/comstock_amy2018_release_2/timeseries_aggregates/by_state/upgrade=0/state=CA/up00-ca-warehouse.csv data/ --no-sign-request

python3 rate_engine.py    # verifies bill reproduction
python3 lp_skeleton.py    # runs dispatch optimization
```

---

## Related Work

- [`bess_market_analysis`](https://github.com/simen-zhu/bess_market_analysis) — California C&I market screening across 14 ComStock building types; identifies building types with highest BESS IRR potential
- [`bess-california-roi`](https://bess-california-roi.netlify.app) — interactive ROI calculator (deployed)

---

*Rate data: PG&E B-19S tariff, Ava Community Energy B19S-Bright Choice, as of Nov 2025. ComStock data: NREL 2024 release, public domain.*

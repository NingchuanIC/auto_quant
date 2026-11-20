---
name: factor-research
description: Translate a financial hypothesis into a daily Qlib factor and design a reproducible factor check.
---

Inspect the market field catalog before selecting terms. Use a bounded historical lookback and check observability at signal time, including any delayed financial fields. Negative Ref offsets and centered windows leak future data. Run validate_factor_expression for static checks. Propose factor.validate for finite-value coverage in a representative window. Reuse a FactorSpec or ValidatedFactor when only the validation dates change.

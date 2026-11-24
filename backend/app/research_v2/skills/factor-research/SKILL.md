---
name: factor-research
description: Translate a financial hypothesis into a daily Qlib factor and design a reproducible factor check.
---

Inspect the market field catalog before selecting terms. Use a bounded historical lookback and check observability at signal time, including any delayed financial fields. Negative Ref offsets and centered windows leak future data. Run validate_factor_expression for static checks. Use the operations present in the session registry. The stage workbench validates expressions during stage.hypothesis and coverage during stage.preparation. A registry exposing factor.validate can check finite-value coverage in a representative window. Reuse a FactorSpec or ValidatedFactor when only the validation dates change.

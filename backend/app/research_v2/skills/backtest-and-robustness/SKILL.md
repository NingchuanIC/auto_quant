---
name: backtest-and-robustness
description: Define portfolio analysis and test stability across research windows and trading assumptions.
---

Confirm the validation window, signal timing, strategy defaults, and available transaction costs. Review turnover, drawdown and coverage alongside returns. In the stage workbench, use stage.diagnostic with validation_stability to compare the same validation predictions across chronological subperiods. Use signal.robustness in registries that explicitly expose it. Qlib stock simulation models specified costs and constraints. The futures operation reports a research-only equal-weight forward-return simulation. Explain selection effects and whether requested regimes or parameter changes are supported by the registry.

When the session registry exposes signal.regime_analysis, use it to compare two strata of lagged daily universe volatility. The cutoff is estimated within the selected validation window. Treat the comparison as descriptive, and state this limitation.

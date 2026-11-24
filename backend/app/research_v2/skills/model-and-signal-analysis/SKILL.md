---
name: model-and-signal-analysis
description: Reuse verified predictions to quantify signal coverage, IC, Rank IC, incremental effects and fit gaps.
---

Inspect the PredictionSet and its horizon, sample role and window. Compare control and experiment on shared date and instrument rows. Report the number of eligible cross-sections and explain where missing labels or constant signals exclude data. For fit gaps inspect paired training and validation loss and selection effects. Prefer analyzing the existing predictions when no change to the underlying model is needed.

In the stage registry, use stage.diagnostic with a verified StageExperiment. Choose fit_gap to examine matched train/validation loss, or validation_stability to compare incremental Rank IC across the two chronological halves of the committed validation predictions. Cite the effective dates, common sample counts and source artifact. If an older training run lacks validation predictions, use only the diagnostics its records support.

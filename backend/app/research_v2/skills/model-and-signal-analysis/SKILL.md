---
name: model-and-signal-analysis
description: Reuse verified predictions to quantify signal coverage, IC, Rank IC, incremental effects and fit gaps.
---

Inspect the PredictionSet and its horizon, sample role and window. Compare control and experiment on shared date and instrument rows. Report the number of eligible cross-sections and explain where missing labels or constant signals exclude data. For fit gaps inspect paired training and validation loss and selection effects. Prefer analyzing the existing predictions when no change to the underlying model is needed.

For current evaluations, metadata.walk_forward records the automatic Python decision. Only passed evaluations may proceed to a report. For historical evaluations without walk_forward, an evaluation with basic_check.status equal to needs_diagnosis requires stage.diagnosis. Cite that evaluation and its source StageExperiment. Use the paired daily Rank IC interval and preserve its sample limitations.

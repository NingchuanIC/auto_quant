---
name: experiment-design
description: Define reproducible controls, date splits, market and model settings for a factor experiment.
---

The control uses a frozen baseline pool. The experiment uses exactly that pool plus the candidate. Specify chronological train and validation windows and one reserved holdout; leave room for the two trading days needed by the default label. Reuse the baseline, label, universe and dates in a matched comparison. Inspect actual dates and factor IDs before proposing training. Validation helped select the model and cannot serve as the final test.

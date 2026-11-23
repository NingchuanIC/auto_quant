---
name: experiment-configuration
description: Suggest and validate stock or futures experiment settings.
---
Use experiment_schema and research_status. Stock and futures markets differ. Targets start at the t+1 close. The default one-day target ends at t+2. Stocks also support a five-trading-day target ending at t+6. Preserve the requested horizon. Confirm settings only when the research is WAITING_FOR_SETTINGS and the user explicitly requests confirmation.

# Module contracts

Pydantic contracts live in `backend/app/contracts/research.py` and are re-exported by each module; implementations depend on shared contracts, never on another implementation. Each module has an abstract interface, mock and unimplemented future implementation. ExecutionContext supplies run, iteration and correlation IDs. Graph state stores only serialized contracts and references. The mock feature configuration is illustrative and is not validated by Qlib.

Hypothesis produces FactorSpecification; preparation checks the selected model and samples required data; experiment returns mock recorder and artifact references; evaluation returns null metrics; reflection consumes normalized evaluation and proposes a mock revision. The implementation and validation modules are retained as dormant interfaces and are not workflow stages. The experimental and control groups displayed in preparation are a proposed comparison; neither has been executed.

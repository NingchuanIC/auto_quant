"""Compatibility imports for callers of the original stage registry."""
from .stages import registered_stage_registry
from .stages.common import IterationHandoff
from .stages.hypothesis.stage import HypothesisOptions, hypothesis_preflight
from .stages.iteration.stage import iteration_preflight
from .stages.factors import save_stage_factor

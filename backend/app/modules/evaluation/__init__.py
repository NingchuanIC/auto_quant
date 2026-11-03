"""Evaluation stage public interface."""

from .contracts import EvaluationInput, EvaluationOutput
from .module import EvaluationModule, MockEvaluation, FutureEvaluation, RealEvaluation

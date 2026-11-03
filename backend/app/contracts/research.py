"""Compatibility exports for the original shared-contract import path.

Each stage owns its contracts in app.modules.<stage>.contracts. Keep these
aliases for older callers and serialized objects that reference this module.
"""

from datetime import date
from typing import Literal
from pydantic import Field, model_validator
from app.contracts.base import Contract, ArtifactReference
from app.integrations.qlib.contracts import FactorSpecification, QlibDataConfig, QlibExperimentConfig
from app.modules.hypothesis.contracts import HypothesisInput, DataRequirement, FormulaDescription, HypothesisOutput
from app.modules.preparation.contracts import PreparationSettings, PreparationInput, PreparedFactor, PreparedRequirement, PreparationOutput
from app.modules.implementation.contracts import ImplementationInput, ImplementationOutput
from app.modules.validation.contracts import ValidationInput, ValidationOutput
from app.modules.experiment.contracts import ExperimentInput, ExperimentOutput
from app.modules.evaluation.contracts import EvaluationInput, EvaluationOutput
from app.modules.reflection.contracts import ReflectionInput, ReflectionOutput

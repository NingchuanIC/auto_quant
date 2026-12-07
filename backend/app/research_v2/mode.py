from enum import Enum


class ResearchMode(str, Enum):
    ADAPTIVE = 'adaptive'
    BUDGET_DRIVEN = 'budget_driven'

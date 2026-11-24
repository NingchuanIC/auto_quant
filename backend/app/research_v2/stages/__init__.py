from importlib import import_module
from pathlib import Path

from ..capabilities import Registry


def registered_stage_registry():
    registry = Registry()
    for path in sorted(Path(__file__).parent.glob('*/stage.json')):
        module = import_module(f'{__name__}.{path.parent.name}.stage')
        registry.register(module.stage)
    return registry

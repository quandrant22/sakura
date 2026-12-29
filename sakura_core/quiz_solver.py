"""Compatibility alias -> plugins.muiv.quiz_solver (domain vertical extracted from sakura_core)."""
import importlib as _il
import sys as _sys

_sys.modules[__name__] = _il.import_module('plugins.muiv.quiz_solver')

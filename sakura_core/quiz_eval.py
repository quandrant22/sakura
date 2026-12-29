"""Compatibility alias -> eval.quiz_eval (domain vertical extracted from sakura_core)."""
import importlib as _il
import sys as _sys

_sys.modules[__name__] = _il.import_module('eval.quiz_eval')

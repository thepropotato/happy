"""A method defined twice in one class silently replaces the first."""

import ast
from pathlib import Path

import happy


def test_no_class_defines_a_method_twice():
    # 1.3.0 ADDED A SECOND Happy.heard FOR VOICE NOTES; IT REPLACED THE MICROPHONE'S, AND EVERY SPOKEN REQUEST CRASHED.
    twice = []
    for path in Path(happy.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef):
                names = [f.name for f in node.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                         and not any(isinstance(d, ast.Attribute) and d.attr in ("setter", "getter", "deleter") for d in f.decorator_list)]
                twice += [f"{path.name}: {node.name}.{name}" for name in set(names) if names.count(name) > 1]
    assert not twice, twice


def test_the_microphone_reaches_the_request():
    from happy.app import Happy

    begun = []

    class Loop:
        def call_soon_threadsafe(self, fn, *args):
            fn(*args)

    one = Happy.__new__(Happy)
    one.loop = Loop()
    one.listener = None
    one.begin = lambda text, how, heard=None: begun.append((text, how))
    one.heard("what time is it", "wake")
    assert begun == [("what time is it", "wake")]

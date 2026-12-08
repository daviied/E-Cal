"""Checks the MicroPython export (cvsync.pyexport): the text it writes, and
that the program runs, on the PC, with stand-ins for the HP Prime's modules:
`cas.caseval` is a small numeric solver (enough for hp.solve_eq here, not the
real CAS), and HP.py is the user's module as they gave it.

    python tests/test_pyexport.py
"""
import math
import os
import re
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cvsync import pyexport  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


CAS_FUNCS = {}  # functions the program defined with :=


def py_expr(text, env):
    text = text.replace("^", "**").replace("π", "pi")
    scope = dict(vars(math), log10=math.log10, ln=math.log, pi=math.pi, e=math.e)
    scope.update(CAS_FUNCS)
    scope.update(env)
    return eval(text, {"__builtins__": {}}, scope)


def fake_caseval(cmd):
    m = re.fullmatch(r"subst\(solve\((.*),(\w+)\),\[(.*)\],\[(.*)\]\)", cmd)
    if m:
        eq, want, names, vals = m.groups()
        env = dict(zip(names.split(","), [float(x) for x in vals.split(",")])) if names else {}
        lhs, rhs = eq.split("=", 1)

        def f(x):
            env[want] = x
            return py_expr(lhs, env) - py_expr(rhs, env)
        roots = []
        for start in (-1e3, -10.0, -1.0, 0.5, 1.0, 10.0, 1e3):
            x0, x1 = start, start * 1.01 + 0.01
            try:
                for _ in range(200):
                    f0, f1 = f(x0), f(x1)
                    if f1 == f0:
                        break
                    x0, x1 = x1, x1 - f1 * (x1 - x0) / (f1 - f0)
                if abs(f(x1)) < 1e-9 and not any(abs(x1 - r) < 1e-6 for r in roots):
                    roots.append(round(x1, 9))
            except (ZeroDivisionError, OverflowError, ValueError):
                pass
        return "[" + ",".join(repr(r) for r in sorted(roots)) + "]"
    m = re.fullmatch(r"approx\(subst\((.*),\[(.*)\],\[(.*)\]\)\)", cmd)
    if m:
        expr, names, vals = m.groups()
        return repr(py_expr(expr, dict(zip(names.split(","), map(float, vals.split(","))))))
    m = re.fullmatch(r"approx\((.*)\)", cmd)
    if m:
        return repr(py_expr(m.group(1), {}))
    m = re.fullmatch(r"(\w+)\((.*)\):=(.*)", cmd)
    if m:
        name, params, body = m.groups()
        params = params.split(",")
        CAS_FUNCS[name] = lambda *a: py_expr(body, dict(zip(params, a)))
        return "Done"
    raise AssertionError("unexpected CAS command " + cmd)


def run(source, answers):
    """Runs a program, typing `answers` at its prompts; answers what it printed."""
    printed = []
    feed = iter(answers)
    mods = {
        "hpprime": types.SimpleNamespace(eval=lambda s: None),
        "Registers": types.SimpleNamespace(Get=lambda: 0, Store=lambda v: None),
        "cas": types.SimpleNamespace(caseval=fake_caseval),
    }
    saved = {k: sys.modules.get(k) for k in list(mods) + ["HP"]}
    sys.modules.update({k: types.ModuleType(k) for k in mods})
    for k, ns in mods.items():
        sys.modules[k].__dict__.update(vars(ns))
    builtins = dict(__builtins__ if isinstance(__builtins__, dict) else vars(__builtins__))
    def fake_input(prompt=""):
        printed.append(prompt)
        return next(feed, "2")
    builtins["input"] = fake_input
    builtins["print"] = lambda *a, **k: printed.append(" ".join(str(x) for x in a))
    try:
        hp = types.ModuleType("HP")
        hp.__dict__["__builtins__"] = builtins
        with open(os.path.join(HERE, "HP_sample.py"), encoding="utf-8") as f:
            exec(f.read(), hp.__dict__)
        sys.modules["HP"] = hp
        exec(source, {"__builtins__": builtins, "__name__": "__main__"})
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return printed


def line(role, **kw):
    base = {"id": kw.pop("id", role), "role": role, "hidden": False, "latex": "", "varName": "",
            "label": "", "value": "", "expr": ""}
    base.update(kw)
    return base


TREE = {
    "globals": {"lines": [line("none", latex="g=9.81"), line("none", latex="c=3\\cdot10^8")]},
    "folders": [{"id": 1, "name": "Circuits", "parent_id": None,
                 "data": {"lines": [line("none", latex="f\\left(x\\right)=2x"),
                                    line("none", latex="h\\left(x\\right)=3x")]}}],
}
CALC = {"name": "Ohm's law", "folder_id": 1, "data": {"locked": False, "lines": [
    line("input", varName="V", label="Voltage", value="12"),
    line("input", varName="I", label="Current", value="2"),
    line("input", varName="theta", label="Angle", value="0"),
    line("none", latex="R=\\frac{V}{I}"),
    line("none", latex="P=VI"),
    line("none", latex="x^2+1"),
    line("none", latex="R\\cdot k=P"),
    line("output", label="Resistance", expr="R"),
    line("output", label="Power", expr="P"),
    line("output", label="Doubled", expr="f\\left(P\\right)"),
    line("output", label="Weight", expr="g\\cdot\\cos\\left(\\theta\\right)"),
    line("output", label="Log", expr="\\log\\left(100\\right)"),
    line("output", label="k", expr="k"),
]}}

WANT = '''import HP as hp
import math
# left out: x^2+1 (not an equation)

g = 9.81
def f(x):
    return 2*x
V = hp.enter_float("Voltage: ")
I = hp.enter_float("Current: ")
theta = hp.enter_float("Angle: ")
R = V/I
P = V*I
k = hp.solve_eq("R*k=P", [R, None, P], ["R", "k", "P"])[0]
hp.Output(R)  # Resistance
hp.Output(P)  # Power
hp.Output(f(P))  # Doubled
hp.Output(g*math.cos(theta))  # Weight
hp.Output(math.log10(100))  # Log
hp.Output(k)  # k
'''


def values(printed):
    """What hp.Output printed: each line just before a "Store in Register" menu."""
    return [printed[i - 1].strip() for i, p in enumerate(printed) if p.startswith("Select an Option")]


def main():
    src = pyexport.program(CALC, TREE)
    assert pyexport.filename(CALC) == "Ohm_s_law.py", pyexport.filename(CALC)
    assert src == WANT, "\n" + src
    print("ok   the program reads like the example (unused shared lines left out)")
    got = values(run(src, ["12", "2", "0"]))
    assert got == ["6.0", "24", "48", "9.81", "2.0", "4"], got
    print("ok   runs: R=6, P=24, f(P)=48, g*cos(0)=9.81, log(100)=2, k=4 by hp.solve_eq")
    print("all export checks passed")


if __name__ == "__main__":
    main()

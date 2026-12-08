"""A web calculator as a short MicroPython program for the HP Prime's Python
app, written the way a person would type it:

    import HP as hp
    V = hp.enter_float("Voltage: ")
    I = hp.enter_float("Current: ")
    R = V/I
    hp.Output(R)  # Resistance

    program(calc, tree) -> the program's text

HP.py (the user's helpers, with Registers.py) must be in the same Python
app. Lines go in the web app's order, one statement each:
  - Input           V = hp.enter_float("Voltage: ")
  - Eq  R = ...     R = <the right side, in Python>
  - Eq  f(x) = ...  def f(x): return ...
  - Eq  other "="   with exactly one name not known yet at that point:
                    x = hp.solve_eq("x^2=a", [None, a], ["x", "a"])[0]
  - Output          hp.Output(<expression>)  # its label
Eq lines that are not equations are left out. Shared lines (global, then
each folder from the outermost down) come first, but only those the
calculator actually uses. The web app's log is base 10 (math.log10).
"""
import keyword
import re

from . import mathconv as M
from .sync import GREEK_SPELLED, calc_var, web_lines

PY_FUNCS = {
    "sin": "math.sin", "cos": "math.cos", "tan": "math.tan", "asin": "math.asin",
    "acos": "math.acos", "atan": "math.atan", "sinh": "math.sinh", "cosh": "math.cosh",
    "tanh": "math.tanh", "asinh": "math.asinh", "acosh": "math.acosh", "atanh": "math.atanh",
    "ln": "math.log", "log": "math.log10", "exp": "math.exp", "sqrt": "math.sqrt",
    "abs": "abs", "floor": "math.floor", "ceil": "math.ceil", "round": "round",
    "max": "max", "min": "min",
}
RESERVED = set(keyword.kwlist) | {"hp", "math", "print", "input", "abs", "round", "max", "min"}


class Unsupported(ValueError):
    pass


def py_name(name):
    """A variable's name in Python: θ -> theta, a keyword gets a _."""
    n = "".join(GREEK_SPELLED.get(c, c) for c in name)
    n = re.sub(r"\W", "_", n)
    if not n or n[0].isdigit():
        n = "v" + n
    return n + "_" if n in RESERVED else n


def var_name(name):
    """An Input's variable name as its math-fields spell it in the tree:
    theta -> θ, Vin -> V_in."""
    n = calc_var(name)
    if n and "_" not in n and len(n) > 1:
        n = n[0] + "_" + n[1:]
    return n


_PREC = {"if": 0, "cmp": 1, "+": 2, "-": 2, "*": 3, "/": 3, "neg": 4, "^": 5, "atom": 6}


def _prec(n):
    if isinstance(n, M.When):
        return _PREC["if"]
    if isinstance(n, M.Cmp):
        return _PREC["cmp"]
    if isinstance(n, M.Bin):
        return _PREC[n.op]
    if isinstance(n, M.Neg) or (isinstance(n, M.Num) and n.text.startswith("-")):
        return _PREC["neg"]
    return _PREC["atom"]


def py(n, funcs):
    """Tree -> Python expression."""
    def wrap(child, need):
        s = py(child, funcs)
        return "(" + s + ")" if _prec(child) < need else s

    if isinstance(n, M.Num):
        return n.text
    if isinstance(n, M.Sym):
        return py_name(n.name)
    if isinstance(n, M.Const):
        if n.name == "i":
            return "1j"
        if n.name == "inf":
            return "float('inf')"
        return "math." + n.name
    if isinstance(n, M.Neg):
        return "-" + wrap(n.a, _PREC["neg"])
    if isinstance(n, M.Bin):
        if n.op == "^":
            # Python's ** binds tighter than a unary minus on its left.
            return wrap(n.a, _PREC["atom"]) + "**" + wrap(n.b, _PREC["neg"])
        p = _PREC[n.op]
        return wrap(n.a, p) + n.op + wrap(n.b, p + 1)
    if isinstance(n, M.Cmp):
        op = "==" if n.op == "=" else n.op
        return wrap(n.a, 2) + op + wrap(n.b, 2)
    if isinstance(n, M.Fact):
        return "math.factorial(" + py(n.a, funcs) + ")"
    if isinstance(n, M.When):
        return wrap(n.a, 1) + " if " + wrap(n.c, 1) + " else " + wrap(n.b, 1)
    if isinstance(n, M.Call):
        if n.name in funcs:
            name = py_name(n.name)
        elif n.name in PY_FUNCS:
            name = PY_FUNCS[n.name]
        elif n.name == "surd" and len(n.args) == 2:
            return wrap(n.args[0], _PREC["atom"]) + "**(1/" + wrap(n.args[1], _PREC["atom"]) + ")"
        elif n.name == "logb" and len(n.args) == 2:
            return "math.log(" + py(n.args[0], funcs) + "," + py(n.args[1], funcs) + ")"
        elif n.name == "mod" and len(n.args) == 2:
            return wrap(n.args[0], 3) + "%" + wrap(n.args[1], 4)
        else:
            raise Unsupported("no Python for %s()" % n.name)
        return name + "(" + ",".join(py(a, funcs) for a in n.args) + ")"
    raise Unsupported("matrices are not exported")


def _syms(n, out):
    """Variable names in a tree, in the order they first appear."""
    if isinstance(n, M.Sym):
        if n.name not in out:
            out.append(n.name)
    for slot in getattr(n, "__slots__", ()):
        v = getattr(n, slot)
        items = v if isinstance(v, list) else [v]
        for x in items:
            for y in (x if isinstance(x, list) else [x]):
                if isinstance(y, M.Node):
                    _syms(y, out)
    return out


def _calls(n, out):
    if isinstance(n, M.Call):
        out.add(n.name)
    for slot in getattr(n, "__slots__", ()):
        v = getattr(n, slot)
        items = v if isinstance(v, list) else [v]
        for x in items:
            for y in (x if isinstance(x, list) else [x]):
                if isinstance(y, M.Node):
                    _calls(y, out)
    return out


def _sources(calc, tree):
    folders = {f["id"]: f for f in tree.get("folders", [])}
    chain, fid, seen = [], calc.get("folder_id"), set()
    while fid in folders and fid not in seen:
        seen.add(fid)
        chain.append(folders[fid])
        fid = folders[fid].get("parent_id")
    out = [(True, (tree.get("globals") or {}).get("lines") or [])]
    for f in reversed(chain):
        out.append((True, (f.get("data") or {}).get("lines") or []))
    out.append((False, web_lines(calc.get("data") or {})))
    return out


def filename(calc):
    base = re.sub(r"[^A-Za-z0-9_]+", "_", calc.get("name") or "").strip("_") or "calc"
    if base[0].isdigit():
        base = "c_" + base
    return base[:40] + ".py"


def program(calc, tree):
    # Each statement: (code, names it defines, names it uses, shared?)
    stmts = []
    skipped = []
    known = set()
    funcs = set()
    for shared, lines in _sources(calc, tree):
        for l in lines:
            role = l.get("role")
            label = (l.get("label") or "").strip()
            if role == "input":
                v = var_name(l.get("varName"))
                if not v:
                    continue
                prompt = (label or v) + ": "
                stmts.append(("%s = hp.enter_float(%s)" % (py_name(v), _q(prompt)), {v}, set(), set(), shared))
                known.add(v)
                continue
            text = l.get("expr" if role == "output" else "latex") or ""
            if not text.strip():
                continue
            try:
                t = M.parse_latex(text)
                if role == "output":
                    code = "hp.Output(%s)" % py(t, funcs) + ("  # " + label if label else "")
                    stmts.append((code, set(), set(_syms(t, [])), _calls(t, set()), shared))
                elif isinstance(t, M.Cmp) and t.op == "=" and isinstance(t.a, M.Call) \
                        and all(isinstance(a, M.Sym) for a in t.a.args):
                    funcs.add(t.a.name)
                    params = [py_name(a.name) for a in t.a.args]
                    code = "def %s(%s):\n    return %s" % (py_name(t.a.name), ", ".join(params), py(t.b, funcs))
                    stmts.append((code, {"()" + t.a.name}, set(), _calls(t.b, set()), shared))
                elif isinstance(t, M.Cmp) and t.op == "=" and isinstance(t.a, M.Sym):
                    v = t.a.name
                    code = "%s = %s" % (py_name(v), py(t.b, funcs))
                    stmts.append((code, {v}, set(_syms(t.b, [])), _calls(t.b, set()), shared))
                    known.add(v)
                elif isinstance(t, M.Cmp) and t.op == "=":
                    names = _syms(t, [])
                    unknown = [n for n in names if n not in known]
                    if len(unknown) != 1:
                        raise Unsupported("%d unknowns" % len(unknown))
                    want = unknown[0]
                    vals = ", ".join("None" if n == want else py_name(n) for n in names)
                    code = "%s = hp.solve_eq(%s, [%s], [%s])[0]" % (
                        py_name(want), _q(M.to_prime(t)), vals, ", ".join(_q(n) for n in names))
                    stmts.append((code, {want}, set(names) - {want}, set(), shared))
                    known.add(want)
                else:
                    raise Unsupported("not an equation")
            except (M.ConvertError, Unsupported, IndexError, RecursionError) as e:
                if not shared:
                    skipped.append("%s (%s)" % (text, e))

    # Shared lines only where the calculator uses what they define.
    need, keep = set(), []
    for code, defines, uses, calls, shared in reversed(stmts):
        wanted = not shared or (defines & need)
        if wanted:
            keep.append(code)
            need |= uses | {"()" + c for c in calls}
    keep.reverse()

    out = ["import HP as hp"]
    if any("math." in c for c in keep):
        out.append("import math")
    for s in skipped:
        out.append("# left out: " + s)
    out.append("")
    out += keep
    return "\n".join(out) + "\n"


def _q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'

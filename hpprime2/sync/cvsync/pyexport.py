"""A web calculator as a MicroPython program for the HP Prime's Python app.

    program(calc, tree) -> the program's text

The program uses the user's own helper module, HP.py (with Registers.py),
which must be in the same Python app: `import HP as hp`. Run, it:
  - asks for each Input with hp.enter_float (Enter leaves it unknown; r
    recalls a register, as HP.py allows);
  - fills in every unknown it can with hp.solve_eq, one equation at a time:
    an equation with exactly one unknown is solved for it, again and again
    until nothing more can be found. So a definition like P = V*I gives P
    from V and I, and also V from P and I if V was left empty;
  - shows each Output with hp.Output (which offers to store it in a
    register).

Lines come in the web app's order: the global lines, those of each folder
from the outermost down to the calculator's own, then the calculator's.
Eq lines that are equations (`=`) are what solve_eq works on; `f(x)=...`
defines a CAS function; other Eq lines (plain expressions, inequalities)
are left out, with a note.

Every name goes to the CAS with a "z" in front (V -> zV, θ -> ztheta), so a
variable can never be taken for a CAS command or constant (e, i, C, ...).
The web app's log is base 10, the CAS's log10.
"""
import datetime
import re

from . import mathconv as M
from .sync import GREEK_SPELLED, calc_var, web_lines

CAS_NAMES = {"log": "log10"}


def var_name(name):
    """An Input's variable name as its math-fields spell it in the tree:
    theta -> θ, Vin -> V_in."""
    n = calc_var(name)
    if n and "_" not in n and len(n) > 1:
        n = n[0] + "_" + n[1:]
    return n


def cas_name(name):
    return "z" + "".join(GREEK_SPELLED.get(c, c) for c in name)


def _rename(n, funcs):
    """The tree with every variable and user function given its CAS name."""
    def r(x):
        return _rename(x, funcs)

    if isinstance(n, M.Sym):
        return M.Sym(cas_name(n.name))
    if isinstance(n, M.Bin):
        return M.Bin(n.op, r(n.a), r(n.b))
    if isinstance(n, M.Cmp):
        return M.Cmp(n.op, r(n.a), r(n.b))
    if isinstance(n, M.Neg):
        return M.Neg(r(n.a))
    if isinstance(n, M.Fact):
        return M.Fact(r(n.a))
    if isinstance(n, M.When):
        return M.When(r(n.c), r(n.a), r(n.b))
    if isinstance(n, M.Mat):
        return M.Mat([[r(c) for c in row] for row in n.rows], n.vector)
    if isinstance(n, M.Call):
        name = cas_name(n.name) if n.name in funcs else CAS_NAMES.get(n.name, n.name)
        return M.Call(name, [r(a) for a in n.args])
    return n


def _syms(n, out):
    """Variable names in a tree, in the order they first appear."""
    if isinstance(n, M.Sym):
        if n.name not in out:
            out.append(n.name)
    for slot in getattr(n, "__slots__", ()):
        v = getattr(n, slot)
        if isinstance(v, M.Node):
            _syms(v, out)
        elif isinstance(v, list):
            for x in v:
                if isinstance(x, list):
                    for y in x:
                        _syms(y, out)
                elif isinstance(x, M.Node):
                    _syms(x, out)
    return out


def _cas(n, funcs):
    return M.to_prime(_rename(n, funcs)).replace("π", "pi")


def _shared_chain(calc, tree):
    folders = {f["id"]: f for f in tree.get("folders", [])}
    chain, fid, seen = [], calc.get("folder_id"), set()
    while fid in folders and fid not in seen:
        seen.add(fid)
        chain.append(folders[fid])
        fid = folders[fid].get("parent_id")
    out = [("Global lines", (tree.get("globals") or {}).get("lines") or [])]
    for f in reversed(chain):
        out.append(('Folder "%s"' % f["name"], (f.get("data") or {}).get("lines") or []))
    return out


def _filename(name):
    base = re.sub(r"[^A-Za-z0-9_]+", "_", name or "").strip("_") or "calc"
    if base[0].isdigit():
        base = "c_" + base
    return base[:40] + ".py"


def filename(calc):
    return _filename(calc.get("name"))


def program(calc, tree, now=None):
    sources = _shared_chain(calc, tree) + [("This calculator", web_lines(calc.get("data") or {}))]
    lines = [(where, l) for where, ls in sources for l in ls]

    # User functions first, so a call to one is known wherever it is.
    funcs = set()
    parsed = []
    notes = []
    for where, l in lines:
        role = l.get("role") if l.get("role") in ("input", "output") else "none"
        text = l.get({"none": "latex", "output": "expr"}.get(role, "value")) or ""
        tree_ = None
        if role != "input" and text.strip():
            try:
                tree_ = M.parse_latex(text)
            except (M.ConvertError, IndexError, RecursionError) as e:
                notes.append("%s: left out %r (%s)" % (where, text, e))
                continue
            if isinstance(tree_, M.Cmp) and tree_.op == "=" and isinstance(tree_.a, M.Call):
                funcs.add(tree_.a.name)
        parsed.append((where, role, l, tree_))

    names = {}  # CAS name -> name shown to the user

    def show(name):
        names.setdefault(cas_name(name), name)
        return cas_name(name)

    inputs, defs, eqs, outputs = [], [], [], []
    for where, role, l, t in parsed:
        label = (l.get("label") or "").strip()
        if role == "input":
            v = var_name(l.get("varName"))
            if not v:
                notes.append("%s: an Input with no variable name was left out" % where)
                continue
            inputs.append((show(v), label or v, v))
        elif role == "output":
            if t is None:
                continue
            vs = [show(s) for s in _syms(t, [])]
            try:
                outputs.append((label or M.to_prime(t), _cas(t, funcs), vs))
            except M.ConvertError as e:
                notes.append("%s: left out the Output %r (%s)" % (where, label, e))
        elif t is not None:
            try:
                plain = M.to_prime(t)
                if isinstance(t, M.Cmp) and t.op == "=" and isinstance(t.a, M.Call):
                    defs.append((plain, _cas(t.a, funcs) + ":=" + _cas(t.b, funcs)))
                elif isinstance(t, M.Cmp) and t.op == "=":
                    eqs.append((plain, _cas(t, funcs), [show(s) for s in _syms(t, [])]))
                else:
                    notes.append("%s: %s is not an equation, so it was left out" % (where, plain))
            except M.ConvertError as e:
                notes.append("%s: left out a line (%s)" % (where, e))

    out = []
    w = out.append
    w("# CalcVault: %s" % calc.get("name", ""))
    w("# Exported %s. Needs HP.py and Registers.py in the same Python app."
      % (now or datetime.date.today()).isoformat())
    w("# Enter leaves an input empty: it is then solved for, if the equations allow.")
    for n in notes:
        w("# Note: " + n)
    w("import HP as hp")
    w("from cas import caseval")
    w("")
    w("NAMES = {%s}" % ", ".join("%r: %r" % kv for kv in names.items()))
    w("")
    if defs:
        w("# Functions")
        for plain, cmd in defs:
            w("caseval(%r)  # %s" % (cmd, plain))
        w("")
    w("# Equations, solved with hp.solve_eq: (equation, its variables)")
    w("EQS = [")
    for plain, eq, vs in eqs:
        w("    (%r, [%s]),  # %s" % (eq, ", ".join(repr(v) for v in vs), plain))
    w("]")
    w("")
    w("")
    w("def ask():")
    w("    v = {}")
    for c, label, v in inputs:
        prompt = label if label == v else "%s (%s)" % (label, v)
        w("    v[%r] = hp.enter_float(%r)" % (c, prompt + ": "))
    w("    return v")
    w(_RUNTIME)
    w("def show(v):")
    if not outputs:
        w("    print('No outputs')")
    for label, expr, vs in outputs:
        w("    put(v, %r, %r, [%s])" % (label, expr, ", ".join(repr(x) for x in vs)))
    w("")
    w("")
    w("def main():")
    w("    hp.Clear()")
    w("    v = ask()")
    w("    solve(v)")
    w("    hp.Clear()")
    w("    show(v)")
    w("")
    w("")
    w("main()")
    return "\n".join(out) + "\n"


# The part every program shares.
_RUNTIME = '''

def num(x):
    try:
        return hp.to_val(x)
    except Exception:
        return None


def solve(v):
    # Any equation with exactly one unknown is solved for it, until no
    # equation can give anything more.
    found = True
    while found:
        found = False
        for eq, names in EQS:
            vals = [v.get(n) for n in names]
            if vals.count(None) != 1:
                continue
            want = names[vals.index(None)]
            try:
                ans = hp.solve_eq(eq, [None if x is None else float(x) for x in vals], names)
            except Exception:
                continue
            ans = [a for a in ans if isinstance(a, (int, float))]
            if not ans:
                continue
            if len(ans) > 1:
                pick = hp.Selection(["%s = %s" % (NAMES.get(want, want), a) for a in ans])
                try:
                    ans = [ans[int(pick) - 1]]
                except Exception:
                    ans = ans[:1]
            v[want] = ans[0]
            found = True


def put(v, label, expr, names):
    missing = [NAMES.get(n, n) for n in names if v.get(n) is None]
    print(label + ":")
    if missing:
        print("  unknown (needs " + ", ".join(missing) + ")")
        return
    if names:
        cmd = ("approx(subst(" + expr + ",[" + ",".join(names) + "],["
               + ",".join(str(float(v[n])) for n in names) + "]))")
    else:
        cmd = "approx(" + expr + ")"
    r = caseval(cmd)
    x = num(r)
    hp.Output(r if x is None else x)

'''

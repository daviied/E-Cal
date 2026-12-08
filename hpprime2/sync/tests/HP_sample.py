# The user's HP.py helper module, as they gave it (2026-12-07), for
# tests/test_pyexport.py. The exported programs import it as `import HP as hp`.
from hpprime import eval as ev
import Registers
import math
from cas import caseval


letters = ["x","y","z"]



def Clear():
    ev('PRINT()')

def enter(val):
    tmp = input(val)
    print(tmp + "\n")
    return tmp

def enter_float(val):
    tmp = input(val)
    print(tmp + "\n")
    if(tmp == ""):
        return None

    if (tmp == "r" or tmp == "R"):

        return Registers.Get()

    elif (tmp == "a" or tmp == "A"):
        return math.pi * (enter_float("Enter the radius")**2)


    else:
        try:
            base = ""
            exponent = ""
            flag = True
            for a in tmp:


                if (a == "e"):
                    flag = False

                if flag == True:
                    base = base + str(a)
                else:
                    if (a != "e"):
                        exponent = exponent + str(a)

            if (exponent == ""):
                exponent = "0"

            final = to_val(base) * (10**to_val(exponent))

            return final
        except:
            return None


def Selection(val):
    text = "Select an Option:\n"
    count = 0

    for option in val:
        count = count + 1
        text = text + str(count) + ".) " + str(option) + "\n"

    return enter_float(text)


def Store(val):
    sel = Selection(["Store in Register", "Dont Store in Register"])
    sel = int(sel)

    if (sel == 1):

        Registers.Store(val)

    elif (sel == 2):
        None

def to_array(data):
    str_tmp = ""
    restricted = ["{","}","[","]"]
    ar = []
    for a in data:
        if (a == ","):
            #print(str_tmp)
            ar.append(to_val(str_tmp))
            str_tmp = ""

        else:

            if (a not in restricted):
                str_tmp = str_tmp + str(a)

    ar.append(to_val(str_tmp))

    return ar


def solve_eq(eq, vals, names):
    Solve_for = ""
    known_n = []
    known_v = []
    for n, x in zip(names, vals):
        if x is None:
            if Solve_for == "":
                Solve_for = n
        else:
            known_n.append(n)
            known_v.append(str(x))

    if vals.count(None) != 1:
        print("Leave exactly one value empty")
        enter_float("")



    cmd = ("subst(solve(" + eq + "," + Solve_for + "),["
        + ",".join(known_n) + "],["
        + ",".join(known_v) + "])")



    ans = to_array(caseval(cmd))


    return ans


def to_val(data):
    if (data == ""):
        return ""
    ft = float(data)
    it = int(ft)
    if ft == it:
        return it
    return ft


def Output(vals):
    try:
        for i in vals:
            print(str(i))
            Store(i)
    except:
        print(str(vals))
        Store(vals)
    enter_float("Continue?")

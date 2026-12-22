"""Store float temporaries of rebuilt shaders as uint bit patterns.

vkd3d/SPIRV-Cross output keeps integers (coordinates, flags) in float registers via asfloat/asint.
Small integers are float denormals, which some GPU back ends (FXC/Tint in browsers) flush to zero.
This pass turns every `float*` local named rN / _NNN into `uint*` storage, so bits are never
interpreted as floats unless a float operation really consumes them.
"""
import re

NAME = r'(?:r\d+|_\d+)'
DECL = re.compile(r'^(\s*)float([234]?)\s+(' + NAME + r')\b(.*)$')
LHS = re.compile(r'^(\s*)(' + NAME + r')((?:\.[xyzwrgba]{1,4})?)\s*(\+=|-=|\*=|/=|=)(?!=)\s*(.*);\s*$')
READ = None


def _read_re(names):
    alt = '|'.join(sorted((re.escape(n) for n in names), key=len, reverse=True))
    return re.compile(r'(?<![\w.])(' + alt + r')((?:\.[xyzwrgba]{1,4})?)(?![\w(])')


def _wrap_reads(expr, rd):
    return rd.sub(lambda m: 'asfloat(' + m.group(1) + m.group(2) + ')', expr)


def transform_body(body):
    lines = body.split('\n')
    names = set()
    for ln in lines:
        m = DECL.match(ln.rstrip('\r'))
        if m:
            names.add(m.group(3))
    if not names:
        return body
    rd = _read_re(names)
    out = []
    for ln in lines:
        cr = '\r' if ln.endswith('\r') else ''
        s = ln.rstrip('\r')
        m = DECL.match(s)
        if m:
            ind, dim, name, rest = m.groups()
            rest = rest.strip()
            if rest.startswith(';'):
                out.append(f'{ind}uint{dim} {name};{cr}')
            elif rest.startswith('='):
                rhs = rest[1:].strip()
                assert rhs.endswith(';'), s
                rhs = _wrap_reads(rhs[:-1].strip(), rd)
                out.append(f'{ind}uint{dim} {name} = asuint({rhs});{cr}')
            else:
                raise ValueError('unhandled decl: ' + s)
            continue
        m = LHS.match(s)
        if m:
            ind, name, sw, op, rhs = m.groups()
            rhs = _wrap_reads(rhs, rd)
            if op == '=':
                out.append(f'{ind}{name}{sw} = asuint({rhs});{cr}')
            else:
                out.append(f'{ind}{name}{sw} = asuint(asfloat({name}{sw}) {op[0]} ({rhs}));{cr}')
            continue
        out.append(_wrap_reads(s, rd) + cr)
    return '\n'.join(out)


def transform(txt):
    """Apply to every `void comp_main()` body in a .compute file."""
    nl = '\r\n' if '\r\n' in txt else '\n'
    t = txt.replace('\r\n', '\n')
    res = []
    pos = 0
    pat = re.compile(r'^void comp_main\(\)\n\{\n', re.M)
    while True:
        m = pat.search(t, pos)
        if not m:
            res.append(t[pos:])
            break
        res.append(t[pos:m.end()])
        end = t.index('\n}\n', m.end())
        res.append(transform_body(t[m.end():end]))
        pos = end
    return ''.join(res).replace('\n', nl)


def _match_paren(s, i):
    """s[i] == '(' -> index of matching ')'"""
    d = 0
    for j in range(i, len(s)):
        if s[j] == '(':
            d += 1
        elif s[j] == ')':
            d -= 1
            if d == 0:
                return j
    raise ValueError('unbalanced')


def simplify(txt):
    # asint(asfloat(X)) -> asint(X) ; asuint(asfloat(X)) -> asuint(X)   (X is an int/uint expression)
    for fn in ('asint', 'asuint'):
        key = fn + '(asfloat('
        while True:
            i = txt.find(key)
            if i < 0:
                break
            o1 = i + len(fn)            # '(' of fn
            o2 = i + len(key) - 1       # '(' of asfloat
            c2 = _match_paren(txt, o2)
            c1 = _match_paren(txt, o1)
            if c1 == c2 + 1:
                txt = txt[:o2 - len('asfloat')] + txt[o2 + 1:c2] + txt[c2 + 1:]
            else:  # asuint(asfloat(X) op ...) -> not a pure round trip, mark and skip
                txt = txt[:i] + fn + '(\x00asfloat(' + txt[i + len(key):]
        txt = txt.replace('\x00', '')
    return txt


def _split_args(s):
    out, d, cur = [], 0, ''
    for ch in s:
        if ch == '(':
            d += 1
        elif ch == ')':
            d -= 1
        if ch == ',' and d == 0:
            out.append(cur.strip()); cur = ''
        else:
            cur += ch
    out.append(cur.strip())
    return out


def simplify_vec(txt):
    """asuint(floatN(a0,..)) -> uintN(u0,..), where u_i = X for asfloat(X) else asuint(a_i)."""
    pat = re.compile(r'asuint\(float([234])\(')
    pos = 0
    while True:
        m = pat.search(txt, pos)
        if not m:
            return txt
        n = m.group(1)
        o_fl = m.end() - 1           # '(' of floatN(
        c_fl = _match_paren(txt, o_fl)
        o_as = m.start() + len('asuint')
        c_as = _match_paren(txt, o_as)
        if c_as != c_fl + 1:
            pos = m.end(); continue
        args = _split_args(txt[o_fl + 1:c_fl])
        conv = []
        for a in args:
            if a.startswith('asfloat(') and _match_paren(a, len('asfloat')) == len(a) - 1:
                conv.append(a[len('asfloat('):-1])
            else:
                conv.append('asuint(' + a + ')')
        rep = 'uint' + n + '(' + ', '.join(conv) + ')'
        txt = txt[:m.start()] + rep + txt[c_as + 1:]
        pos = m.start() + 1

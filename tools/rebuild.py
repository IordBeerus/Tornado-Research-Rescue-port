"""Rebuild working ShaderLab source from a compiled Unity 6 player shader (D3D11 DXBC programs).

Pipeline per program: DXBC -> vkd3d-compiler -> SPIR-V -> spirv-cross -> HLSL, then
restore Unity names (constant buffers, textures, samplers) from the shader's reflection
data and vertex semantics from the DXBC signatures.
"""
import os, re, struct, subprocess, tempfile, sys, json, hashlib
import ushader

BLEND = ['Zero', 'One', 'DstColor', 'SrcColor', 'OneMinusDstColor', 'SrcAlpha', 'OneMinusSrcColor',
         'DstAlpha', 'OneMinusDstAlpha', 'SrcAlphaSaturate', 'OneMinusSrcAlpha']
BLENDOP = ['Add', 'Sub', 'RevSub', 'Min', 'Max', 'LogicalClear', 'LogicalSet', 'LogicalCopy',
           'LogicalCopyInverted', 'LogicalNoop', 'LogicalInvert', 'LogicalAnd', 'LogicalNand', 'LogicalOr',
           'LogicalNor', 'LogicalXor', 'LogicalEquiv', 'LogicalAndReverse', 'LogicalAndInverted',
           'LogicalOrReverse', 'LogicalOrInverted', 'Multiply', 'Screen', 'Overlay', 'Darken', 'Lighten',
           'ColorDodge', 'ColorBurn', 'HardLight', 'SoftLight', 'Difference', 'Exclusion', 'HSLHue',
           'HSLSaturation', 'HSLColor', 'HSLLuminosity']
CMP = ['Disabled', 'Never', 'Less', 'Equal', 'LEqual', 'Greater', 'NotEqual', 'GEqual', 'Always']
CULL = ['Off', 'Front', 'Back']
SOP = ['Keep', 'Zero', 'Replace', 'IncrSat', 'DecrSat', 'Invert', 'IncrWrap', 'DecrWrap']
WRAP = ['repeat', 'clamp', 'mirror', 'mirroronce']
FILTER = ['point', 'linear', 'trilinear']
TEXDIM = {1: 'Any', 2: '2D', 3: '3D', 4: 'Cube', 5: '2DArray', 6: 'CubeArray'}


# ---------------------------------------------------------------- DXBC signatures
def dxbc_signatures(dxbc):
    out = {}
    nchunks = struct.unpack_from("<I", dxbc, 28)[0]
    for i in range(nchunks):
        off = struct.unpack_from("<I", dxbc, 32 + 4 * i)[0]
        tag = dxbc[off:off + 4].decode('ascii', 'replace')
        size = struct.unpack_from("<I", dxbc, off + 4)[0]
        data = dxbc[off + 8: off + 8 + size]
        if tag in ('ISGN', 'OSGN', 'ISG1', 'OSG1', 'OSG5', 'PCSG'):
            count = struct.unpack_from("<I", data, 0)[0]
            elems = []
            esize = 32 if tag.endswith('1') else (28 if tag == 'OSG5' else 24)
            for k in range(count):
                b = 8 + k * esize
                if tag.endswith('1'):
                    stream, name_off, sidx, sv, ctype, reg, mask, rw, minp = struct.unpack_from("<IIIIIIBBxxI", data, b)
                elif tag == 'OSG5':
                    stream, name_off, sidx, sv, ctype, reg, mask, rw = struct.unpack_from("<IIIIIIBB", data, b)
                else:
                    name_off, sidx, sv, ctype, reg, mask, rw = struct.unpack_from("<IIIIIBB", data, b)
                end = data.index(b'\0', name_off)
                name = data[name_off:end].decode()
                elems.append(dict(name=name, index=sidx, sv=sv, ctype=ctype, reg=reg, mask=mask))
            out[tag[:4].replace('1', 'N').replace('5', 'N')] = elems
    return out


# ---------------------------------------------------------------- decompile
def decompile(dxbc, stage):
    key = hashlib.sha1(dxbc).hexdigest()[:16]
    cache = f"/home/claude/rip/cache/{key}.hlsl"
    if os.path.exists(cache):
        return open(cache).read()
    os.makedirs("/home/claude/rip/cache", exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "p.dxbc"); spv = os.path.join(td, "p.spv")
        open(src, "wb").write(dxbc)
        r = subprocess.run(["vkd3d-compiler", "-x", "dxbc-tpf", "-b", "spirv-binary", "-o", spv, src],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("vkd3d failed: " + r.stderr[-800:])
        r = subprocess.run(["spirv-cross", spv, "--hlsl", "--shader-model", "50"], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("spirv-cross failed: " + r.stderr[-800:])
        open(cache, "w").write(r.stdout)
        return r.stdout


# ---------------------------------------------------------------- reflection
def sampler_name(bits):
    f = FILTER[bits & 3] if (bits & 3) < 3 else 'linear'
    u, v, w = (bits >> 2) & 3, (bits >> 4) & 3, (bits >> 6) & 3
    if u == v == w:
        wrap = WRAP[u]
    else:
        wrap = f"{WRAP[u]}U_{WRAP[v]}V_{WRAP[w]}W"
    name = f"sampler_{f}_{wrap}"
    if bits & 0x100:
        name += "_compare"
    return name


def merged_reflection(prog_common, names, variant):
    """Combine m_CommonParameters (name indices) with the per-variant parameter blob."""
    cbs = {}   # name -> dict(size, members{name: member})
    binds = {}  # register -> cb name
    textures = {}  # register -> (name, samplerReg, dim)
    samplers = {}  # register -> name
    buffers = {}  # register -> name

    def add_member(cb, m):
        cbs[cb]["members"][m["name"]] = m

    def nm(i):
        return names.get(i, f"_unknown{i}")

    for cb in prog_common["m_ConstantBuffers"]:
        cname = nm(cb["m_NameIndex"])
        cbs.setdefault(cname, dict(size=cb["m_Size"], members={}))
        for v in cb["m_VectorParams"]:
            add_member(cname, dict(name=nm(v["m_NameIndex"]), offset=v["m_Index"], dim=v["m_Dim"], rows=1,
                                   matrix=False, array=v["m_ArraySize"], type=v["m_Type"]))
        for v in cb["m_MatrixParams"]:
            add_member(cname, dict(name=nm(v["m_NameIndex"]), offset=v["m_Index"], dim=4, rows=v["m_RowCount"],
                                   matrix=True, array=v["m_ArraySize"], type=v["m_Type"]))
    for b in prog_common["m_ConstantBufferBindings"]:
        binds[b["m_Index"]] = nm(b["m_NameIndex"])
    for t in prog_common["m_TextureParams"]:
        textures[t["m_Index"]] = (nm(t["m_NameIndex"]), t["m_SamplerIndex"], t["m_Dim"])
    for b in prog_common["m_BufferParams"]:
        buffers[b["m_Index"]] = nm(b["m_NameIndex"])
    for s in prog_common["m_Samplers"]:
        samplers[s.get("m_BindPoint", s.get("bindPoint"))] = sampler_name(s.get("m_Sampler", s.get("sampler", 0)))

    if variant is not None:
        for cb in variant["cbs"]:
            cbs.setdefault(cb["name"], dict(size=cb["size"], members={}))
            cbs[cb["name"]]["size"] = max(cbs[cb["name"]]["size"], cb["size"])
            for m in cb["members"]:
                t, rows, cols, ismat, arr, off = m["raw"]
                add_member(cb["name"], dict(name=m["name"], offset=off, dim=cols, rows=rows, matrix=bool(ismat),
                                            array=arr, type=t))
        for t in variant["textures"]:
            textures[t["reg"]] = (t["name"], t["sampler"], t["dim"])
        for b in variant["binds"]:
            binds[b["index"]] = b["name"]
        for o in variant["others"]:
            if o["kind"] == 4:
                samplers[o["bindPoint"]] = sampler_name(o["bits"])
            elif o["kind"] == 2:
                buffers[o["index"]] = o["name"]
    for reg, (tname, sreg, dim) in textures.items():
        if sreg is not None and sreg >= 0 and sreg not in samplers:
            samplers[sreg] = "sampler" + tname
    return dict(cbs=cbs, binds=binds, textures=textures, samplers=samplers, buffers=buffers)


# ---------------------------------------------------------------- HLSL rewriting
CB_RX = re.compile(r"cbuffer (\w+) : register\(b(\d+)\)\s*\{\s*float4 (\w+)\[(\d+)\] : packoffset\(c0\);\s*\};", re.S)


def scalar_type(t):
    return {0: 'float', 1: 'int', 2: 'bool', 3: 'half', 4: 'short', 5: 'uint'}.get(t, 'float')


def member_decl(m):
    base = scalar_type(m["type"])
    if base == 'bool':
        base = 'int'
    if m["matrix"]:
        decl = f"{base}{m['rows']}x{m['dim']} {m['name']}"
    elif m["dim"] > 1:
        decl = f"{base}{m['dim']} {m['name']}"
    else:
        decl = f"{base} {m['name']}"
    if m["array"] > 0:
        decl += f"[{m['array']}]"
    return decl + ";"


def member_slots(m):
    """yield (slot, comp, expression) for every float component the member occupies"""
    arr = max(1, m["array"])
    # constants are stored as raw bits (uint4): integers never pass through float storage
    if m["type"] in (0, 3):
        conv = lambda e: f"asuint((float)({e}))"
    else:
        conv = lambda e: f"asuint((int)({e}))"
    for a in range(arr):
        ref = m["name"] + (f"[{a}]" if m["array"] > 0 else "")
        if m["matrix"]:
            R, C = m["rows"], m["dim"]
            for k in range(C):
                slot = m["offset"] // 16 + a * C + k
                for r in range(R):
                    yield slot, r, conv(f"{ref}[{r}][{k}]")
        else:
            byte = m["offset"] + a * 16
            slot, c0 = byte // 16, (byte % 16) // 4
            if m["dim"] == 1:
                yield slot, c0, conv(ref)
            else:
                for c in range(m["dim"]):
                    if c0 + c < 4:
                        yield slot, c0 + c, conv(f"{ref}.{'xyzw'[c]}")


def wrap_bits(body, arrname):
    out = []
    i = 0
    pat = re.compile(r"\b" + re.escape(arrname) + r"\[")
    while True:
        m = pat.search(body, i)
        if not m:
            out.append(body[i:])
            break
        out.append(body[i:m.start()])
        depth = 0
        j = m.end() - 1
        while True:
            if body[j] == "[":
                depth += 1
            elif body[j] == "]":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        inner = wrap_bits(body[m.end():j], arrname)
        out.append(f"asfloat({arrname}[{inner}])")
        i = j + 1
    return "".join(out)


def rewrite_stage(hlsl, refl, sig, stage, prefix):
    """Return (declarations, body) of one stage."""
    decls = []
    fills = []
    cb_used_members = {}
    uniforms = {}
    bit_arrays = []

    def cb_sub(mo):
        bindreg, arrname, n = int(mo.group(2)), mo.group(3), int(mo.group(4))
        cname = refl["binds"].get(bindreg)
        if cname is None or cname not in refl["cbs"]:
            decls.append(f"// unknown constant buffer b{bindreg}\nstatic float4 {arrname}[{n}];")
            return ""
        cb = refl["cbs"][cname]
        members = sorted(cb["members"].values(), key=lambda m: m["offset"])
        cb_used_members[cname] = members
        # which slots are needed
        dynamic = re.search(re.escape(arrname) + r"\[(?!\d+u?\])", hlsl) is not None
        lits = set(int(x) for x in re.findall(re.escape(arrname) + r"\[(\d+)u?\]", hlsl))
        need = set(range(n)) if dynamic else lits
        slots = {}
        for m in members:
            for slot, comp, expr in member_slots(m):
                if slot in need and slot < n:
                    slots.setdefault(slot, ["0u", "0u", "0u", "0u"])[comp] = expr
        merged = uniforms.setdefault(cname, {})
        for m in members:
            merged.setdefault(m["name"], m)
        decls.append(f"static uint4 {arrname}[{n}];")
        bit_arrays.append(arrname)
        for s in sorted(slots):
            fills.append(f"    {arrname}[{s}] = uint4({', '.join(slots[s])});")
        return ""

    body = CB_RX.sub(cb_sub, hlsl)

    # textures / buffers
    def tex_sub(mo):
        typ, reg = mo.group(1), int(mo.group(2))
        if reg in refl["textures"]:
            name = refl["textures"][reg][0]
        elif reg in refl["buffers"]:
            name = refl["buffers"][reg]
        else:
            name = f"_UnknownTex{reg}"
        return f"{typ} __T{reg}__;"
    body = re.sub(r"^((?:RW)?(?:Texture\w*|StructuredBuffer|ByteAddressBuffer|Buffer)(?:<[^>]+>)?) t(\d+) : register\(t\d+\);",
                  tex_sub, body, flags=re.M)
    body = re.sub(r"^((?:Sampler|SamplerComparison)State) s(\d+) : register\(s\d+\);",
                  lambda mo: f"{mo.group(1)} __S{mo.group(2)}__;", body, flags=re.M)
    # rename uses
    body = re.sub(r"\bt(\d+)\b", lambda mo: f"__T{mo.group(1)}__", body)
    body = re.sub(r"\bs(\d+)\b", lambda mo: f"__S{mo.group(1)}__", body)

    def tname(mo):
        reg = int(mo.group(1))
        if reg in refl["textures"]:
            return refl["textures"][reg][0]
        if reg in refl["buffers"]:
            return refl["buffers"][reg]
        return f"{prefix}_UnknownTex{reg}"

    def sname(mo):
        reg = int(mo.group(1))
        return refl["samplers"].get(reg, f"{prefix}_sampler{reg}")
    body = re.sub(r"__T(\d+)__", tname, body)
    body = re.sub(r"__S(\d+)__", sname, body)

    # drop duplicate resource declarations (two registers can map to the same inline sampler)
    seen = set()
    lines = []
    for ln in body.split("\n"):
        mdecl = re.match(r"^((?:Sampler|SamplerComparison)State|(?:RW)?Texture\w*(?:<[^>]+>)?|StructuredBuffer<[^>]+>) (\w+);$", ln)
        if mdecl:
            if mdecl.group(2) in seen:
                continue
            seen.add(mdecl.group(2))
        lines.append(ln)
    body = "\n".join(lines)

    # semantics
    def fix_struct(struct_name, sig_elems, regprefix):
        nonlocal body
        m = re.search(r"struct " + struct_name + r"\s*\{(.*?)\};", body, re.S)
        if not m:
            return
        inner = m.group(1)
        byreg = {}
        for e in sig_elems or []:
            byreg.setdefault(e["reg"], e)

        def fsub(fm):
            typ, var, reg = fm.group(1), fm.group(2), int(fm.group(3))
            e = byreg.get(reg)
            if e is None or e["sv"] != 0:
                return fm.group(0)
            sem = e["name"].upper()
            idx = e["index"]
            if sem in ("POSITION", "NORMAL", "TANGENT", "COLOR", "BLENDWEIGHTS", "BLENDINDICES") and idx == 0:
                return f"{typ} {var} : {sem};"
            return f"{typ} {var} : {sem}{idx};"
        new = re.sub(r"(\w+) (" + regprefix + r"(\d+)) : TEXCOORD\d+;", fsub, inner)
        body = body.replace(inner, new)

    if stage == "vertex":
        fix_struct("SPIRV_Cross_Input", sig.get("ISGN"), "v")

    # remove register annotations left over
    body = re.sub(r"\s*:\s*register\([a-z]\d+\)", "", body)

    # constant arrays hold raw bits: decode at every use
    for arrname in bit_arrays:
        body = wrap_bits(body, arrname)

    # entry point + fill call
    main_fn = {"vertex": "vert_main", "fragment": "frag_main", "compute": "comp_main"}[stage]
    if fills:
        fill_fn = f"void {prefix}_fill_constants()\n{{\n" + "\n".join(fills) + "\n}\n"
        body = body.replace(f"void {main_fn}()", fill_fn + f"\nvoid {main_fn}()", 1)
        body = re.sub(r"(void " + main_fn + r"\(\)\s*\{)", r"\1\n    " + prefix + "_fill_constants();", body, count=1)
    if stage != "compute":
        entry = "vert" if stage == "vertex" else "frag"
        body = re.sub(r"\bSPIRV_Cross_Output main\(", f"SPIRV_Cross_Output {entry}(", body)
    # pull resource declarations out of the body
    resources = []
    keep = []
    for ln in body.split("\n"):
        if re.match(r"^((?:Sampler|SamplerComparison)State|(?:RW)?Texture\w*(?:<[^>]+>)?|(?:RW)?StructuredBuffer<[^>]+>|(?:RW)?ByteAddressBuffer|(?:RW)?Buffer<[^>]+>) \w+;$", ln):
            resources.append(ln)
        else:
            keep.append(ln)
    body = "\n".join(keep)
    if stage == "compute":
        # compute keeps the old single-unit layout
        return emit_uniforms(uniforms) + "\n" + "\n".join(resources) + "\n" + "\n\n".join(decls), body
    return dict(uniforms=uniforms, resources=resources, decls=decls, body=body)


def member_size(m):
    comp = 4
    if m["matrix"]:
        per = 16 * m["dim"]
        return per * max(1, m["array"]) - (0 if m["array"] == 0 else 0)
    if m["array"] > 0:
        return 16 * (m["array"] - 1) + comp * m["dim"]
    return comp * m["dim"]


def padded_lines(ms, tag):
    lines = []
    cur = 0
    pad = 0
    for m in ms:
        off = m["offset"]
        if off < cur:
            # overlapping member (same register reused): drop it, it would break the layout
            continue
        while cur < off:
            if cur % 16 == 0 and off - cur >= 16:
                lines.append(f"float4 __pad_{tag}_{pad};"); cur += 16
            else:
                lines.append(f"float __pad_{tag}_{pad};"); cur += 4
            pad += 1
        # arrays and matrices start on a 16-byte boundary; members must not straddle one
        lines.append(member_decl(m))
        cur = off + member_size(m)
    return lines


def emit_uniforms(uniforms):
    out = []
    for cname, members in uniforms.items():
        ms = sorted(members.values(), key=lambda m: m["offset"])
        if cname == "$Globals":
            lines = [member_decl(m) for m in ms]
        else:
            lines = padded_lines(ms, re.sub(r"\W", "", cname))
        if cname == "$Globals":
            out.append("// $Globals\n" + "\n".join(lines))
        else:
            out.append(f"cbuffer {cname}\n{{\n    " + "\n    ".join(lines) + "\n};")
    return "\n\n".join(out)


GLOBAL_DECL_RX = [
    re.compile(r"^static\s+(?:const\s+)?[A-Za-z_][\w<>,]*\s+(\w+)\s*(?:\[[^\]]*\])?\s*(?:=.*)?;", re.M),
    re.compile(r"^struct\s+(\w+)", re.M),
    re.compile(r"^(?:static\s+)?(?:inline\s+)?[A-Za-z_][\w<>,]*\s+(\w+)\s*\([^;{]*\)\s*$", re.M),
]


def prefix_stage(text, prefix, keep):
    names = set()
    for rx in GLOBAL_DECL_RX:
        for m in rx.finditer(text):
            names.add(m.group(1))
    names -= set(keep)
    names -= {"if", "for", "while", "switch", "return", "else", "do"}
    if not names:
        return text
    rx = re.compile(r"\b(" + "|".join(sorted((re.escape(n) for n in names), key=len, reverse=True)) + r")\b")
    # do not touch text inside semantics (": TEXCOORD0") - identifiers there are uppercase semantic names, not in names
    return rx.sub(lambda m: prefix + m.group(1), text)


STRUCT_MEMBER = re.compile(r"^\s*(.*?)\s+(\w+)\s*:\s*(\w+)\s*;\s*$")
SYSTEM_PS_ONLY = {"SV_ISFRONTFACE", "SV_SAMPLEINDEX", "SV_PRIMITIVEID", "SV_COVERAGE", "SV_RENDERTARGETARRAYINDEX", "SV_VIEWPORTARRAYINDEX"}


def _struct(body, name):
    m = re.search(r"struct " + name + r"\s*\{(.*?)\};", body, re.S)
    if not m:
        return None, []
    mems = []
    for ln in m.group(1).split("\n"):
        mm = STRUCT_MEMBER.match(ln)
        if mm:
            mems.append((mm.group(1), mm.group(2), mm.group(3)))
    return m, mems


def link_signatures(v, f):
    """Direct3D links stages by register position: give the pixel input the vertex output's exact layout."""
    vm, vout = _struct(v["body"], "SPIRV_Cross_Output")
    fm, fin = _struct(f["body"], "SPIRV_Cross_Input")
    if not vm or not fm:
        return
    pos = [x for x in vout if x[2].upper() == "SV_POSITION"]
    rest = [x for x in vout if x[2].upper() != "SV_POSITION"]
    vout = pos + rest
    v["body"] = v["body"][:vm.start()] + "struct SPIRV_Cross_Output\n{\n" + "".join(
        f"    {t} {n} : {sem};\n" for t, n, sem in vout) + "};" + v["body"][vm.end():]
    by_sem = {sem.upper(): (t, n, sem) for t, n, sem in fin}
    lines = []
    used = set()
    for i, (t, n, sem) in enumerate(vout):
        key = sem.upper()
        if key in by_sem:
            ft, fn, fsem = by_sem[key]
            lines.append(f"    {ft} {fn} : {fsem};")
            used.add(key)
        else:
            base = re.sub(r"^(?:nointerpolation|noperspective|centroid|linear|sample)\s+", "", t)
            lines.append(f"    {t} __pf_unused{i} : {sem};" if base == t else f"    {t} __pf_unused{i} : {sem};")
    for ft, fn, fsem in fin:
        if fsem.upper() not in used:
            lines.append(f"    {ft} {fn} : {fsem};")
    f["body"] = f["body"][:fm.start()] + "struct SPIRV_Cross_Input\n{\n" + "\n".join(lines) + "\n};" + f["body"][fm.end():]


def apply_structured(hlsl, dxbc, refl):
    """vkd3d emits structured buffers as word-indexed typed buffers; turn them back into StructuredBuffers."""
    import compute_rebuild, dxbcdecl
    try:
        decls = dxbcdecl.declarations(dxbc)
    except Exception:
        return hlsl
    extra = []
    for d in decls:
        if d["kind"] not in ("dcl_resource_structured", "dcl_uav_structured"):
            continue
        space = "u" if "uav" in d["kind"] else "t"
        reg, stride = d["reg"], d["stride"]
        words = max(1, stride // 4)
        var = f"{space}{reg}"
        name = refl["buffers"].get(reg, f"_UnknownBuffer{space}{reg}") if space == "t" else f"_UnknownUAV{reg}"
        sname = "uint" if words == 1 else f"__pf_words{words}"
        if words > 1:
            extra.append(f"struct __pf_words{words} {{ uint w[{words}]; }};")
        new, n = re.subn(r"^(?:RW)?Buffer<[^>]+> " + var + r" : register\(\w\d+\);",
                         f"{'RW' if space == 'u' else ''}StructuredBuffer<{sname}> {name};", hlsl, flags=re.M)
        if n:
            hlsl = compute_rebuild.rewrite_structured(new, var, name, words, space == "u")
    return "\n".join(dict.fromkeys(extra)) + ("\n" if extra else "") + hlsl


def combine_stages(v, f):
    """One HLSL unit holding both stages without stage guards."""
    link_signatures(v, f)
    uni = {}
    for st in (v, f):
        for cname, members in st["uniforms"].items():
            dst = uni.setdefault(cname, {})
            for k, m in members.items():
                dst.setdefault(k, m)
    res = []
    for st in (v, f):
        for r in st["resources"]:
            if r not in res:
                # same name declared with a different type in the other stage: keep the first
                name = r.split()[-1]
                if any(x.split()[-1] == name for x in res):
                    continue
                res.append(r)
    vtext = "\n".join(v["decls"]) + "\n" + v["body"]
    ftext = "\n".join(f["decls"]) + "\n" + f["body"]
    helper_rx = re.compile(r"^struct (__pf_words\d+) \{ uint w\[\d+\]; \};\n?", re.M)
    helpers = dict.fromkeys(m.group(0).rstrip("\n") for m in helper_rx.finditer(vtext + "\n" + ftext))
    keep = [re.search(r"struct (\w+)", h).group(1) for h in helpers]
    vtext = helper_rx.sub("", vtext)
    ftext = helper_rx.sub("", ftext)
    vtext = prefix_stage(vtext, "vs_", ["vert"] + keep)
    ftext = prefix_stage(ftext, "ps_", ["frag"] + keep)
    return emit_uniforms(uni) + "\n\n" + "\n".join(helpers) + "\n" + "\n".join(res) + "\n\n" + vtext + "\n\n" + ftext


# ---------------------------------------------------------------- variant choice
def choose(prog, kwnames, prefer, avoid):
    subs = [s for tier in prog["m_PlayerSubPrograms"] for s in tier]
    blobidx = [b for tier in prog["m_ParameterBlobIndices"] for b in tier]
    if not subs:
        return None, None, None

    def score(s):
        kws = {kwnames[i] for i in s["m_KeywordIndices"]}
        sc = 0
        for k in kws:
            if k in prefer:
                sc += 10
            elif any(a in k for a in avoid):
                sc -= 100
            else:
                sc -= 1
        return sc
    best = max(range(len(subs)), key=lambda i: score(subs[i]))
    s = subs[best]
    return s, (blobidx[best] if best < len(blobidx) else None), {kwnames[i] for i in s["m_KeywordIndices"]}


def choose_matching(prog, kwnames, target_kws, prefer, avoid):
    subs = [s for tier in prog["m_PlayerSubPrograms"] for s in tier]
    blobidx = [b for tier in prog["m_ParameterBlobIndices"] for b in tier]
    if not subs:
        return None, None, None
    best, bs = None, -1e9
    for i, s in enumerate(subs):
        kws = {kwnames[k] for k in s["m_KeywordIndices"]}
        sc = len(kws & target_kws) * 10 - len(kws - target_kws) * 20
        if sc > bs:
            best, bs = i, sc
    s = subs[best]
    return s, (blobidx[best] if best < len(blobidx) else None), {kwnames[k] for k in s["m_KeywordIndices"]}


# ---------------------------------------------------------------- ShaderLab
def fmt_float(v):
    if abs(v - round(v)) < 1e-6:
        return str(int(round(v)))
    return repr(float(v))


def properties_block(pf):
    lines = []
    for p in pf["m_PropInfo"]["m_Props"]:
        attrs = "".join(f"[{a}] " for a in p["m_Attributes"])
        fl = p["m_Flags"]
        flags = ""
        if fl & 1: flags += "[HideInInspector] "
        if fl & 2: flags += "[PerRendererData] "
        if fl & 4: flags += "[NoScaleOffset] "
        if fl & 8: flags += "[Normal] "
        if fl & 16: flags += "[HDR] "
        if fl & 32: flags += "[Gamma] "
        if fl & 128: flags += "[MainTexture] "
        if fl & 256: flags += "[MainColor] "
        d = [p[f"m_DefValue[{i}]"] for i in range(4)]
        desc = p["m_Description"].replace('"', "'")
        t = p["m_Type"]
        if t == 0:
            typ, val = "Color", f"({', '.join(fmt_float(x) for x in d)})"
        elif t == 1:
            typ, val = "Vector", f"({', '.join(fmt_float(x) for x in d)})"
        elif t == 2:
            typ, val = "Float", fmt_float(d[0])
        elif t == 3:
            typ, val = f"Range({fmt_float(d[1])}, {fmt_float(d[2])})", fmt_float(d[0])
        elif t == 4:
            dim = TEXDIM.get(p["m_DefTexture"]["m_TexDim"], "2D")
            typ, val = dim, f"\"{p['m_DefTexture']['m_DefaultName']}\" {{}}"
        elif t == 5:
            typ, val = "Int", fmt_float(d[0])
        else:
            typ, val = "Float", fmt_float(d[0])
        lines.append(f"        {attrs}{flags}{p['m_Name']} (\"{desc}\", {typ}) = {val}")
    return "    Properties\n    {\n" + "\n".join(lines) + "\n    }\n"


def sv(v):
    return v["val"], (None if v["name"] in ("<noninit>", "") else v["name"])


def state_block(st, ind="        "):
    out = []

    def emit(cmd, v, table=None):
        val, name = sv(v)
        if name:
            out.append(f"{ind}{cmd} [{name}]")
            return
        if table:
            out.append(f"{ind}{cmd} {table[int(val)] if int(val) < len(table) else int(val)}")
        else:
            out.append(f"{ind}{cmd} {fmt_float(val)}")

    b = st["rtBlend0"]
    sb, db = sv(b["srcBlend"]), sv(b["destBlend"])
    sba, dba = sv(b["srcBlendAlpha"]), sv(b["destBlendAlpha"])

    def bn(x):
        return f"[{x[1]}]" if x[1] else BLEND[int(x[0])]
    if sb[1] or db[1] or not (int(sb[0]) == 1 and int(db[0]) == 0) or not (int(sba[0]) == 1 and int(dba[0]) == 0):
        out.append(f"{ind}Blend {bn(sb)} {bn(db)}, {bn(sba)} {bn(dba)}")
    op = sv(b["blendOp"])
    if op[1] or int(op[0]) != 0:
        out.append(f"{ind}BlendOp {('[' + op[1] + ']') if op[1] else BLENDOP[int(op[0])]}")
    cm = sv(b["colMask"])
    if cm[1]:
        out.append(f"{ind}ColorMask [{cm[1]}]")
    elif int(cm[0]) != 15:
        m = int(cm[0])
        s = "".join(c for bit, c in ((8, 'R'), (4, 'G'), (2, 'B'), (1, 'A')) if m & bit) or "0"
        out.append(f"{ind}ColorMask {s}")
    emit("ZTest", st["zTest"], CMP)
    zw = sv(st["zWrite"])
    out.append(f"{ind}ZWrite [{zw[1]}]" if zw[1] else f"{ind}ZWrite {'On' if zw[0] else 'Off'}")
    emit("Cull", st["culling"], CULL)
    of, ou = sv(st["offsetFactor"]), sv(st["offsetUnits"])
    if of[1] or ou[1] or of[0] or ou[0]:
        out.append(f"{ind}Offset {('[' + of[1] + ']') if of[1] else fmt_float(of[0])}, {('[' + ou[1] + ']') if ou[1] else fmt_float(ou[0])}")
    zc = sv(st["zClip"])
    if not zc[1] and int(zc[0]) == 0:
        out.append(f"{ind}ZClip False")
    a2m = sv(st["alphaToMask"])
    if a2m[1] or a2m[0]:
        out.append(f"{ind}AlphaToMask {('[' + a2m[1] + ']') if a2m[1] else 'On'}")
    # stencil
    sop = st["stencilOp"]
    ref, rm, wm = sv(st["stencilRef"]), sv(st["stencilReadMask"]), sv(st["stencilWriteMask"])
    comp = sv(sop["comp"])
    used = ref[1] or comp[1] or int(comp[0]) not in (0, 8) or int(sv(sop["pass"])[0]) != 0
    for side in ("stencilOpFront", "stencilOpBack"):
        so = st[side]
        if sv(so["comp"])[1] or int(sv(so["comp"])[0]) not in (0, 8) or int(sv(so["pass"])[0]) != 0:
            used = True
    if used:
        def vv(x, table=None):
            return f"[{x[1]}]" if x[1] else (table[int(x[0])] if table else fmt_float(x[0]))
        out.append(f"{ind}Stencil\n{ind}{{")
        out.append(f"{ind}    Ref {vv(ref)}\n{ind}    ReadMask {vv(rm)}\n{ind}    WriteMask {vv(wm)}")
        for side, suf in (("stencilOpFront", "Front"), ("stencilOpBack", "Back")):
            so = st[side]
            out.append(f"{ind}    Comp{suf} {vv(sv(so['comp']), CMP)}")
            out.append(f"{ind}    Pass{suf} {vv(sv(so['pass']), SOP)}")
            out.append(f"{ind}    Fail{suf} {vv(sv(so['fail']), SOP)}")
            out.append(f"{ind}    ZFail{suf} {vv(sv(so['zFail']), SOP)}")
        out.append(f"{ind}}}")
    return "\n".join(out)


def tags_line(tags, ind):
    if not tags:
        return ""
    fixed = []
    for k, v in tags:
        if k.upper() == "LIGHTMODE":
            k = "LightMode"
            # the build has no GBuffer programs; ForwardOnly is drawn by forward, forward+ and deferred renderers
            if v == "UniversalForward":
                v = "UniversalForwardOnly"
        fixed.append((k, v))
    tags = fixed
    return f"{ind}Tags {{ " + " ".join(f"\"{k}\" = \"{v}\"" for k, v in tags) + " }\n"


STUB_SUBSHADER = """    // The game build contains no programs for this shader (not used by its render pipeline).
    SubShader
    {
        Pass
        {
            ColorMask 0
            ZWrite Off
            HLSLPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            float4 vert(float4 p : POSITION) : SV_POSITION { return float4(0, 0, 0, 1); }
            float4 frag() : SV_Target { return 0; }
            ENDHLSL
        }
    }
"""


def rebuild_shader(d, blob, prefer=(), avoid=("INSTANCING", "STEREO", "DOTS", "_LIGHT_LAYERS", "LIGHTMAP_ON",
                                              "DYNAMICLIGHTMAP", "DEBUG_DISPLAY", "PROBE_VOLUMES", "UNITY_COLORSPACE_GAMMA",
                                              "EDITOR_VISUALIZATION", "_RENDER_PASS_ENABLED", "LOD_FADE", "_CLUSTER",
                                              "_FORWARD_PLUS", "_DEFERRED", "SHADOWS_SHADOWMASK", "LIGHTMAP_SHADOW_MIXING",
                                              "_ALPHATEST_ON_DISABLED", "SCREEN_SPACE_OCCLUSION"),
                   pass_filter=None, log=None):
    pf = d["m_ParsedForm"]
    kwnames = pf["m_KeywordNames"]
    out = [f"// Rebuilt from the game's compiled shader by Port Fixes (DXBC decompile). Not the original source.\n",
           f"Shader \"{pf['m_Name']}\"\n{{\n", properties_block(pf)]
    prefer = set(prefer)
    emitted_any = False
    for ssi, ss in enumerate(pf["m_SubShaders"]):
        ss_start = len(out)
        npasses = 0
        out.append("    SubShader\n    {\n")
        out.append(tags_line(ss["m_Tags"]["tags"], "        "))
        if ss.get("m_LOD"):
            out.append(f"        LOD {ss['m_LOD']}\n")
        for pi, ps in enumerate(ss["m_Passes"]):
            names = {v: k for k, v in ps["m_NameIndices"]}
            if ps["m_Type"] == 1:  # UsePass
                out.append(f"        UsePass \"{ps['m_UseName']}\"\n")
                npasses += 1
                continue
            if ps["m_Type"] == 2:  # GrabPass
                out.append(f"        GrabPass {{ \"{ps['m_TextureName']}\" }}\n")
                npasses += 1
                continue
            if pass_filter and not pass_filter(ps):
                continue
            st = ps["m_State"]
            fsub, fblob, fkws = choose(ps["progFragment"], kwnames, prefer, avoid)
            if fsub is None:
                continue
            vsub, vblob, vkws = choose_matching(ps["progVertex"], kwnames, fkws, prefer, avoid)
            if vsub is None:
                continue
            try:
                vprog = blob.program(vsub["m_BlobIndex"])
                fprog = blob.program(fsub["m_BlobIndex"])
                vrefl = merged_reflection(ps["progVertex"]["m_CommonParameters"], names,
                                          blob.params(vblob) if vblob is not None else None)
                frefl = merged_reflection(ps["progFragment"]["m_CommonParameters"], names,
                                          blob.params(fblob) if fblob is not None else None)
                vh = apply_structured(decompile(vprog["dxbc"], "vertex"), vprog["dxbc"], vrefl)
                fh = apply_structured(decompile(fprog["dxbc"], "fragment"), fprog["dxbc"], frefl)
                vpart = rewrite_stage(vh, vrefl, dxbc_signatures(vprog["dxbc"]), "vertex", "vs")
                fpart = rewrite_stage(fh, frefl, dxbc_signatures(fprog["dxbc"]), "fragment", "ps")
                unit = combine_stages(vpart, fpart)
                vbody, fbody = vpart["body"], fpart["body"]
            except Exception as ex:
                if log is not None:
                    log.append(f"{pf['m_Name']} pass {pi} ({st['m_Name']}): FAILED {ex}")
                continue
            if log is not None:
                log.append(f"{pf['m_Name']} pass {pi} ({st['m_Name']}): keywords {sorted(fkws)}")
            out.append("        Pass\n        {\n")
            if st["m_Name"]:
                out.append(f"            Name \"{st['m_Name']}\"\n")
            out.append(tags_line(st["m_Tags"]["tags"], "            "))
            out.append(state_block(st, "            ") + "\n")
            need45 = any(x in unit for x in ("StructuredBuffer", "RWTexture", "ByteAddressBuffer", "RWBuffer"))
            out.append("            HLSLPROGRAM\n")
            out.append("            #pragma vertex vert\n            #pragma fragment frag\n")
            # DXC keeps integer bit patterns held in float temporaries intact (FXC flushes them as denormals)
            out.append("            #pragma use_dxc\n")
            out.append(f"            #pragma target {'4.5' if need45 else '3.5'}\n")
            out.append(f"            // variant: {' '.join(sorted(fkws)) or '(no keywords)'}\n")
            out.append(unit + "\n")
            out.append("            ENDHLSL\n        }\n")
            npasses += 1
        if npasses == 0:
            del out[ss_start:]
            continue
        emitted_any = True
        out.append("    }\n")
    if not emitted_any:
        out.append(STUB_SUBSHADER)
    out.append("}\n")
    return "".join(out)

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
    conv = (lambda e: e) if m["type"] in (0, 3) else (lambda e: f"asfloat({e})")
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


def rewrite_stage(hlsl, refl, sig, stage, prefix):
    """Return (declarations, body) of one stage."""
    decls = []
    fills = []
    cb_used_members = {}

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
                    slots.setdefault(slot, ["0.0", "0.0", "0.0", "0.0"])[comp] = expr
        decl_lines = [member_decl(m) for m in members]
        if cname == "$Globals":
            decls.append("// $Globals\n" + "\n".join(decl_lines))
        else:
            decls.append(f"cbuffer {cname}\n{{\n    " + "\n    ".join(decl_lines) + "\n};")
        decls.append(f"static float4 {arrname}[{n}];")
        for s in sorted(slots):
            fills.append(f"    {arrname}[{s}] = float4({', '.join(slots[s])});")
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

    # entry point + fill call
    main_fn = {"vertex": "vert_main", "fragment": "frag_main", "compute": "comp_main"}[stage]
    if fills:
        fill_fn = f"void {prefix}_fill_constants()\n{{\n" + "\n".join(fills) + "\n}\n"
        body = body.replace(f"void {main_fn}()", fill_fn + f"\nvoid {main_fn}()", 1)
        body = re.sub(r"(void " + main_fn + r"\(\)\s*\{)", r"\1\n    " + prefix + "_fill_constants();", body, count=1)
    if stage != "compute":
        entry = "vert" if stage == "vertex" else "frag"
        body = re.sub(r"\bSPIRV_Cross_Output main\(", f"SPIRV_Cross_Output {entry}(", body)
    return "\n\n".join(decls), body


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
                vh = decompile(vprog["dxbc"], "vertex")
                fh = decompile(fprog["dxbc"], "fragment")
                vdecl, vbody = rewrite_stage(vh, vrefl, dxbc_signatures(vprog["dxbc"]), "vertex", "vs")
                fdecl, fbody = rewrite_stage(fh, frefl, dxbc_signatures(fprog["dxbc"]), "fragment", "ps")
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
            need45 = any(x in (vbody + fbody) for x in ("StructuredBuffer", "RWTexture", "ByteAddressBuffer", "RWBuffer"))
            out.append("            HLSLPROGRAM\n")
            out.append("            #pragma vertex vert\n            #pragma fragment frag\n")
            out.append(f"            #pragma target {'4.5' if need45 else '3.5'}\n")
            out.append(f"            // variant: {' '.join(sorted(fkws)) or '(no keywords)'}\n")
            out.append("            #if defined(SHADER_STAGE_VERTEX)\n")
            out.append(vdecl + "\n\n" + vbody + "\n")
            out.append("            #endif\n            #if defined(SHADER_STAGE_FRAGMENT)\n")
            out.append(fdecl + "\n\n" + fbody + "\n")
            out.append("            #endif\n            ENDHLSL\n        }\n")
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

"""Rebuild .compute source from an AssetRipper-exported ComputeShader .asset (compiled D3D11 DXBC per kernel)."""
import re, sys, os, yaml
sys.path.insert(0, '/home/claude/rip')
import rebuild, dxbcdecl


def load_asset(path):
    src = open(path).read()
    body = src.split('\n', 3)[3]
    body = re.sub(r'^(\s*)- : (\d+)$', r'\1- \2', body, flags=re.M)
    body = re.sub(r'^(\s*cbVariantIndices: )([0-9a-fA-F]*)$', r"\1'\2'", body, flags=re.M)
    body = re.sub(r'^(\s*(?:code|threadGroupSize): )([0-9a-fA-F]+)$', r"\1'\2'", body, flags=re.M)
    return yaml.safe_load(body)["ComputeShader"]


def find_bracket_end(s, i):
    """s[i] == '[' or '(' ; return index of matching close"""
    open_c = s[i]
    close_c = ']' if open_c == '[' else ')'
    depth = 0
    for j in range(i, len(s)):
        if s[j] in '[(':
            depth += 1
        elif s[j] in '])':
            depth -= 1
            if depth == 0:
                return j
    raise ValueError("unbalanced")


def rewrite_structured(body, var, name, words, rw):
    """Replace word-indexed accesses of a structured buffer emulated as (RW)Buffer<uint/uint4>."""
    out = []
    i = 0
    pat = re.compile(r"\b" + re.escape(var) + r"(\[|\.Load\()")
    while True:
        m = pat.search(body, i)
        if not m:
            out.append(body[i:])
            break
        out.append(body[i:m.start()])
        if m.group(1) == '[':
            b = m.end() - 1
            e = find_bracket_end(body, b)
            idx = body[b + 1:e]
        else:
            b = m.end() - 1
            e = find_bracket_end(body, b)
            idx = body[b + 1:e]
        if words == 1:
            out.append(f"{name}[{idx}]")
        else:
            out.append(f"{name}[({idx}) / {words}u].w[({idx}) % {words}u]")
        i = e + 1
    return "".join(out)


def build_kernel(kernel, variant, cbs_all, uv=None):
    if uv is None:
        for u in kernel["uniqueVariants"]:
            if not u.get("keywords"):
                uv = u
                break
    if uv is None:
        uv = kernel["uniqueVariants"][0]
    dx = bytes.fromhex(uv["code"])
    hlsl = rebuild.decompile(dx, "compute")
    decls = dxbcdecl.declarations(dx)
    structured = {}
    for d in decls:
        if d["kind"] in ("dcl_resource_structured", "dcl_uav_structured"):
            structured[("u" if "uav" in d["kind"] else "t", d["reg"])] = d["stride"]
    # cbuffer layouts used by this kernel
    cbidx = [int.from_bytes(bytes.fromhex(uv["cbVariantIndices"])[k:k + 4], "little")
             for k in range(0, len(bytes.fromhex(uv["cbVariantIndices"] or "")), 4)] if uv.get("cbVariantIndices") else []
    refl = dict(cbs={}, binds={}, textures={}, samplers={}, buffers={})
    for k, cb in enumerate(uv.get("cbs") or []):
        layout = cbs_all[cbidx[k]] if k < len(cbidx) and cbidx[k] < len(cbs_all) else next((c for c in cbs_all if c["name"] == cb["name"]), None)
        members = {}
        if layout:
            for p in layout["params"]:
                ismat = p["rowCount"] > 1
                members[p["name"]] = dict(name=p["name"], offset=p["offset"], dim=p["colCount"], rows=p["rowCount"],
                                          matrix=ismat, array=p["arraySize"], type=p["type"])
        refl["cbs"][cb["name"]] = dict(size=layout["byteSize"] if layout else 0, members=members)
        refl["binds"][cb["bindPoint"]] = cb["name"]
    for t in uv.get("textures") or []:
        refl["textures"][t["bindPoint"]] = (t["name"], t["samplerBindPoint"], t["texDimension"])
    for b in uv.get("inBuffers") or []:
        refl["buffers"][b["bindPoint"]] = b["name"]
    for s in uv.get("builtinSamplers") or []:
        refl["samplers"][s["bindPoint"]] = rebuild.sampler_name(s["sampler"])
    for reg, (tname, sreg, dim) in refl["textures"].items():
        if sreg is not None and sreg >= 0 and sreg not in refl["samplers"]:
            refl["samplers"][sreg] = "sampler" + tname
    uavs = {b["bindPoint"]: b["name"] for b in (uv.get("outBuffers") or [])}

    body = hlsl
    # structured buffers (vkd3d 1.2 emits them as word-indexed typed buffers)
    extra = []
    for (space, reg), stride in structured.items():
        words = max(1, stride // 4)
        var = f"{space}{reg}"
        name = (uavs if space == "u" else refl["buffers"]).get(reg, f"_UnknownBuffer{space}{reg}")
        rw = space == "u"
        sname = "uint" if words == 1 else f"__pf_words{words}"
        if words > 1:
            extra.append(f"struct __pf_words{words} {{ uint w[{words}]; }};")
        body = re.sub(r"^(?:RW)?Buffer<[^>]+> " + var + r" : register\(\w\d+\);",
                      f"{'RW' if rw else ''}StructuredBuffer<{sname}> {name};", body, flags=re.M)
        body = rewrite_structured(body, var, name, words, rw)
    # typed UAVs u#
    def usub(mo):
        reg = int(mo.group(1))
        return uavs.get(reg, f"_UnknownUAV{reg}")
    body = re.sub(r"(?<!register\()\bu(\d+)\b", usub, body)
    decl, body = rebuild.rewrite_stage(body, refl, {}, "compute", "k")
    # entry point
    body = re.sub(r"^(\[numthreads\([^\]]+\)\])\s*\nvoid main\(", r"\1\nvoid " + kernel["name"] + "(", body, flags=re.M)
    body = body.replace("void comp_main()", "void comp_main()")
    # fill call for compute
    if "k_fill_constants" in body and "k_fill_constants();" not in body:
        body = re.sub(r"(void comp_main\(\)\s*\{)", r"\1\n    k_fill_constants();", body, count=1)
    return "\n".join(dict.fromkeys(extra)) + "\n" + decl + "\n\n" + body


def build(path):
    cs = load_asset(path)
    variant = next(v for v in cs["variants"] if v["targetRenderer"] == 2)
    cbs_all = variant.get("constantBuffers") or []
    out = [f"// Rebuilt from the game's compiled compute shader '{cs['m_Name']}' by Port Fixes (DXBC decompile).\n"]
    kernels = variant["kernels"]
    for k in kernels:
        out.append(f"#pragma kernel {k['name']} __PF_K_{k['name']}\n")
    # DXC keeps integer bit patterns held in float temporaries intact (FXC flushes them as denormals)
    out.append("#pragma use_dxc\n")
    gkw, lkw = [], []
    for k in kernels:
        for kw in (k.get("globalKeywords") or []):
            if kw not in gkw: gkw.append(kw)
        for kw in (k.get("localKeywords") or []):
            if kw not in lkw: lkw.append(kw)
    for kw in gkw:
        out.append(f"#pragma multi_compile __ {kw}\n")
    for kw in lkw:
        out.append(f"#pragma multi_compile_local __ {kw}\n")
    for k in kernels:
        universe = list((k.get("globalKeywords") or []) + (k.get("localKeywords") or []))
        combos = []
        for entry in (k.get("variantIndices") or [0]):
            if isinstance(entry, dict):
                for key, idx in entry.items():
                    combos.append((str(key).split(), idx))
            else:
                combos.append(([], entry))
        if len(k["uniqueVariants"]) <= 1 or not universe:
            out.append(f"\n#if defined(__PF_K_{k['name']})\n")
            out.append(build_kernel(k, variant, cbs_all))
            out.append(f"\n#endif // {k['name']}\n")
            continue
        for kws, idx in combos:
            cond = [f"defined(__PF_K_{k['name']})"]
            for kw in universe:
                cond.append(("" if kw in kws else "!") + f"defined({kw})")
            out.append(f"\n#if {' && '.join(cond)}\n")
            out.append(build_kernel(k, variant, cbs_all, k["uniqueVariants"][idx]))
            out.append(f"\n#endif // {k['name']} {' '.join(kws)}\n")
    return "".join(out)


if __name__ == "__main__":
    print(build(sys.argv[1]))

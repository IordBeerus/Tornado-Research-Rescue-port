"""Scan DXBC SHEX/SHDR declarations: structured / raw buffers (with strides), UAV typed declarations."""
import struct

OPS = {
    157: "dcl_uav_raw", 158: "dcl_uav_structured", 156: "dcl_uav_typed",
    161: "dcl_resource_raw", 162: "dcl_resource_structured", 88: "dcl_resource",
    159: "dcl_tgsm_raw", 160: "dcl_tgsm_structured", 155: "dcl_thread_group",
}


def chunk(dxbc, tags):
    n = struct.unpack_from("<I", dxbc, 28)[0]
    for i in range(n):
        off = struct.unpack_from("<I", dxbc, 32 + 4 * i)[0]
        tag = dxbc[off:off + 4]
        if tag in tags:
            size = struct.unpack_from("<I", dxbc, off + 4)[0]
            return dxbc[off + 8: off + 8 + size]
    return None


def declarations(dxbc):
    code = chunk(dxbc, (b"SHEX", b"SHDR"))
    toks = struct.unpack_from("<%dI" % (len(code) // 4), code)
    p = 2
    out = []
    while p < len(toks):
        t = toks[p]
        op = t & 0x7FF
        if op == 0x35:  # customdata block: length in next token
            ln = toks[p + 1]
        else:
            ln = (t >> 24) & 0x7F
        if ln == 0:
            break
        if op in OPS:
            ins = toks[p:p + ln]
            name = OPS[op]
            if op in (158, 162):   # structured: operand token, register index, stride
                out.append(dict(kind=name, reg=ins[2], stride=ins[-1]))
            elif op in (157, 161):
                out.append(dict(kind=name, reg=ins[2]))
            elif op in (159, 160):
                out.append(dict(kind=name, reg=ins[2], vals=list(ins[3:])))
            elif op == 155:
                out.append(dict(kind=name, x=ins[1], y=ins[2], z=ins[3]))
            else:
                out.append(dict(kind=name, reg=ins[2] if ln > 2 else None))
        # stop at first non-declaration opcode after decls
        p += ln
    return out

"""Read Unity 6 (6000.x) player shaders: parsed form + compiled D3D11 sub-programs + parameter blobs."""
import struct, lz4.block, re
import UnityPy

UnityPy.config.FALLBACK_UNITY_VERSION = "6000.3.20f1"


def _rstr(b, p):
    n = struct.unpack_from("<i", b, p)[0]
    s = b[p + 4:p + 4 + n].decode("utf-8", "replace")
    p += 4 + n
    p = (p + 3) & ~3
    return s, p


def _ri(b, p):
    return struct.unpack_from("<i", b, p)[0], p + 4


def _is_str(b, p):
    if p + 4 > len(b):
        return False
    n = struct.unpack_from("<i", b, p)[0]
    if not (1 <= n <= 120) or p + 4 + n > len(b):
        return False
    s = b[p + 4:p + 4 + n]
    return all(32 <= c < 127 for c in s)


class Blob:
    def __init__(self, segments):
        if isinstance(segments, (bytes, bytearray)):
            segments = [segments]
        raw = segments[0]
        self.raw = raw
        n = struct.unpack_from("<i", raw, 0)[0]
        self.entries = []
        for i in range(n):
            o, l, seg = struct.unpack_from("<iii", raw, 4 + 12 * i)
            src = segments[seg] if seg < len(segments) else raw
            self.entries.append(src[o:o + l])

    def program(self, idx):
        e = self.entries[idx]
        ver, ptype, alu, tex, flow, temp = struct.unpack_from("<6i", e, 0)
        p = 24
        nkw, p = _ri(e, p)
        kws = []
        for _ in range(nkw):
            s, p = _rstr(e, p)
            kws.append(s)
        clen, p = _ri(e, p)
        code = e[p:p + clen]
        k = code.find(b"DXBC")
        dxbc = None
        if k >= 0:
            size = struct.unpack_from("<I", code, k + 24)[0]
            dxbc = code[k:k + size]
        return dict(type=ptype, keywords=kws, dxbc=dxbc, code=code)

    def params(self, idx):
        """Per-variant parameter blob: constant buffers (with members) and textures."""
        e = self.entries[idx]
        p = 24
        cbs = []
        tex = []
        # constant buffers: name, size, nMembers, members..., nStructs
        while _is_str(e, p):
            name, p = _rstr(e, p)
            size, p = _ri(e, p)
            nm, p = _ri(e, p)
            members = []
            for _ in range(nm):
                mname, p = _rstr(e, p)
                vals = struct.unpack_from("<6i", e, p)
                p += 24
                members.append(dict(name=mname, raw=vals))
            nstruct, p = _ri(e, p)
            structs = []
            for _ in range(nstruct):
                sname, p = _rstr(e, p)
                s_idx, s_arr, s_size, s_nm = struct.unpack_from("<4i", e, p)
                p += 16
                smembers = []
                for _ in range(s_nm):
                    mname, p = _rstr(e, p)
                    vals = struct.unpack_from("<6i", e, p)
                    p += 24
                    smembers.append(dict(name=mname, raw=vals))
                structs.append(dict(name=sname, index=s_idx, arraySize=s_arr, size=s_size, members=smembers))
            cbs.append(dict(name=name, size=size, members=members, structs=structs))
        rest = []
        binds = []
        others = []
        if p + 4 <= len(e):
            nres, p = _ri(e, p)
            for _ in range(nres):
                if not (_is_str(e, p) or (p + 8 <= len(e) and struct.unpack_from("<i", e, p)[0] == 0)):
                    break
                rname, p = _rstr(e, p)
                kind, p = _ri(e, p)
                vals = []
                if kind == 0:  # texture: register, sampler register, dim
                    vals = list(struct.unpack_from("<3i", e, p)); p += 12
                    tex.append(dict(name=rname, reg=vals[0], sampler=vals[1], dim=vals[2]))
                elif kind == 1:  # constant buffer binding: index, array size
                    vals = list(struct.unpack_from("<2i", e, p)); p += 8
                    binds.append(dict(name=rname, index=vals[0], arraySize=vals[1]))
                elif kind == 4:  # inline sampler: bind point, state bits
                    vals = list(struct.unpack_from("<2i", e, p)); p += 8
                    others.append(dict(name=rname, kind=4, bindPoint=vals[0], bits=vals[1]))
                elif kind == 2:  # buffer: index, array size
                    vals = list(struct.unpack_from("<2i", e, p)); p += 8
                    others.append(dict(name=rname, kind=2, index=vals[0], arraySize=vals[1]))
                else:
                    while p + 4 <= len(e) and not _is_str(e, p):
                        v, p = _ri(e, p)
                        vals.append(v)
                    others.append(dict(name=rname, kind=kind, vals=vals))
        while p + 4 <= len(e):
            v, p = _ri(e, p)
            rest.append(v)
        return dict(cbs=cbs, textures=tex, binds=binds, others=others, rest=rest)


def load_shaders(path):
    env = UnityPy.load(path)
    out = {}
    for obj in env.objects:
        if obj.type.name != "Shader":
            continue
        d = obj.read_typetree()
        name = d["m_ParsedForm"]["m_Name"]
        out[name] = (obj, d)
    return out


def get_blob(d, plat=0):
    blob = bytes(d["compressedBlob"])
    segs = []
    for off, cl, dl in zip(d["offsets"][plat], d["compressedLengths"][plat], d["decompressedLengths"][plat]):
        segs.append(lz4.block.decompress(blob[off:off + cl], uncompressed_size=dl))
    return Blob(segs)

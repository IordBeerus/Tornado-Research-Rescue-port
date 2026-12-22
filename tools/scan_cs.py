import re, sys, glob, os
sys.path.insert(0, '/home/claude/rip')
import dxbcdecl
for f in sorted(glob.glob('/mnt/user-data/uploads/TRR Rebuild port/ExportedProject/Assets/ComputeShader/*.asset')):
    src = open(f).read()
    # first variant (D3D11) only: cut at second "targetRenderer"
    parts = src.split("- serializedVersion: 2\n    targetRenderer:")
    d11 = parts[1] if len(parts) > 1 else src
    kernels = re.findall(r"\n      name: (\w+)\n", d11)
    codes = re.findall(r"code: ([0-9a-f]+)", d11)
    print(os.path.basename(f), "kernels", kernels, "variants", len(codes))
    for c in codes[:len(kernels)]:
        dx = bytes.fromhex(c)
        decl = [d for d in dxbcdecl.declarations(dx) if d["kind"] != "dcl_resource" and d["kind"] != "dcl_thread_group"]
        if decl: print("   ", decl)

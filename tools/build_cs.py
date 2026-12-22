import sys, os, glob, subprocess, re
sys.path.insert(0, '/home/claude/rip')
import compute_rebuild
SKIP = {"VrsTexture", "ProbeVolumeSamplingDebugPositionNormal"}
for f in sorted(glob.glob('/mnt/user-data/uploads/TRR Rebuild port/ExportedProject/Assets/ComputeShader/*.asset')):
    name = os.path.basename(f)[:-6]
    if name in SKIP: continue
    try:
        txt = compute_rebuild.build(f)
    except Exception as ex:
        import traceback; print("FAIL", name, ex); traceback.print_exc(); continue
    out = f"/home/claude/rip/csout/{name}.compute"
    open(out, "w", newline="\r\n").write(txt)
    kernels = re.findall(r"#pragma kernel (\w+) (\w+)", txt)
    errs = []
    for k, define in kernels:
        r = subprocess.run(["glslangValidator", "-D", "-D" + define, "-e", k, "-S", "comp", "-V", "-o", "/tmp/c.spv", out], capture_output=True, text=True)
        if r.returncode: errs.append(k + ": " + " | ".join(l for l in r.stdout.split("\n") if "ERROR" in l)[:300])
    print(("OK  " if not errs else "BAD ") + name, errs[:2])

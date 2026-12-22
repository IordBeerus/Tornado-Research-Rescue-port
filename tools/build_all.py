import sys, os, re, subprocess, json
sys.path.insert(0, '/home/claude/rip')
import ushader, rebuild

report = open("/mnt/user-data/uploads/TRR Rebuild port/ExportedProject/PortFixes_report.txt").read()
placeholders = {}
for line in report.split("\n"):
    m = re.match(r"\[placeholder\] (.+?) \| (Assets/.+?\.shader) \| (\w+)", line)
    if m:
        placeholders[m.group(1)] = m.group(2)

def check(txt):
    prog_all = re.findall(r"HLSLPROGRAM(.*?)ENDHLSL", txt, re.S)
    errs = []
    for pi, prog in enumerate(prog_all):
        code = re.sub(r"^\s*#pragma.*$", "", prog, flags=re.M)
        for stage, entry in (("VERTEX", "vert"), ("FRAGMENT", "frag")):
            if "{" not in code: continue
            open('/tmp/chk.hlsl', 'w').write(code)
            r = subprocess.run(["glslangValidator", "-D", "-e", entry, "-S", entry, "-V", "-o", "/tmp/chk.spv", "/tmp/chk.hlsl"],
                               capture_output=True, text=True)
            if r.returncode != 0:
                errs.append(f"pass{pi} {stage}: " + " | ".join(l for l in r.stdout.split("\n") if "ERROR" in l)[:400])
    return errs

results = {}
for path in sys.argv[1:]:
    sh = ushader.load_shaders(path)
    for name, (obj, d) in sh.items():
        if name not in placeholders:
            continue
        log = []
        try:
            txt = rebuild.rebuild_shader(d, ushader.get_blob(d), log=log)
        except Exception as ex:
            results[name] = dict(ok=False, err=f"exception {ex}"); continue
        errs = check(txt)
        fname = "/home/claude/rip/out/" + placeholders[name]
        os.makedirs(os.path.dirname(fname), exist_ok=True)
        open(fname, "w", newline="\r\n").write(txt)
        results[name] = dict(ok=not errs and "FAILED" not in " ".join(log), errs=errs, log=log, path=placeholders[name])
json.dump(results, open("/home/claude/rip/out/results.json", "w"), indent=1)
for n, r in sorted(results.items()):
    print(("OK  " if r["ok"] else "BAD ") + n, "" if r["ok"] else (r.get("errs") or r.get("err") or [l for l in r["log"] if "FAILED" in l])[:2])

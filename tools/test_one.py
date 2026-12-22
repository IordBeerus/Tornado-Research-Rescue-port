import sys; sys.path.insert(0,'/home/claude/rip')
import ushader, rebuild
path, name, out = sys.argv[1], sys.argv[2], sys.argv[3]
sh = ushader.load_shaders(path)
obj, d = sh[name]
log = []
txt = rebuild.rebuild_shader(d, ushader.get_blob(d), log=log)
open(out, "w").write(txt)
print("\n".join(log))

import sys, json; sys.path.insert(0, '/home/claude/rip')
import ushader
sh = ushader.load_shaders(sys.argv[1])
obj, d = sh[sys.argv[2]]
ps = d["m_ParsedForm"]["m_SubShaders"][0]["m_Passes"][0]
print(json.dumps(ps["progFragment"]["m_CommonParameters"]["m_Samplers"], default=str)[:600])

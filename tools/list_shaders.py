import UnityPy, sys
UnityPy.config.FALLBACK_UNITY_VERSION = "6000.3.20f1"
env = UnityPy.load(sys.argv[1])
for obj in env.objects:
    if obj.type.name == "Shader":
        try:
            d = obj.read_typetree()
            name = d["m_ParsedForm"]["m_Name"]
            subs = d["m_ParsedForm"]["m_SubShaders"]
            npass = sum(len(s["m_Passes"]) for s in subs)
            print(obj.path_id, name, "subshaders", len(subs), "passes", npass, "platforms", d.get("platforms"), "blobsizes", [len(b) for b in d.get("compressedBlob",[])][:3] if isinstance(d.get("compressedBlob"),list) else type(d.get("compressedBlob")))
        except Exception as e:
            print(obj.path_id, "ERR", e)

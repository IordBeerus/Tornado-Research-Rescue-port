using System.Collections;
using UnityEngine;
using UnityEngine.Rendering;

// Web-only: logs a few texels of the CAPE/helicity maps so compute output can be checked from the browser console.
public class PortFixesWebDiag : MonoBehaviour
{
#if UNITY_WEBGL && !UNITY_EDITOR
    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
    static void Boot()
    {
        var go = new GameObject("PortFixesWebDiag");
        DontDestroyOnLoad(go);
        go.AddComponent<PortFixesWebDiag>();
    }

    IEnumerator Start()
    {
        var pts = new Vector2Int[] { new Vector2Int(100, 100), new Vector2Int(1000, 1000), new Vector2Int(1900, 300), new Vector2Int(500, 1700) };
        while (true)
        {
            yield return new WaitForSeconds(4f);
            Dump("RawCAPE", ScenarioConfigurationSO.RawCAPEMap, pts, TextureFormat.RFloat);
            Dump("RemappedCAPE", ScenarioConfigurationSO.RemappedCAPETexture, pts, TextureFormat.RGBAFloat);
            Dump("Blended", ScenarioConfigurationSO.BlendedTexture, pts, TextureFormat.RGBAFloat);
            Dump("RawHel", ScenarioConfigurationSO.RawHelicityMap, pts, TextureFormat.RFloat);
        }
    }

    static void Dump(string name, RenderTexture rt, Vector2Int[] pts, TextureFormat fmt)
    {
        if (rt == null || !rt.IsCreated()) { Debug.Log("[PFDiag] " + name + " missing"); return; }
        foreach (var p in pts)
        {
            var pp = p;
            AsyncGPUReadback.Request(rt, 0, pp.x, 1, pp.y, 1, 0, 1, fmt, req =>
            {
                if (req.hasError) { Debug.Log("[PFDiag] " + name + " readback error"); return; }
                var d = req.GetData<float>();
                string s = "";
                for (int i = 0; i < d.Length && i < 4; i++) s += d[i].ToString("0.####") + " ";
                Debug.Log("[PFDiag] " + name + " @" + pp.x + "," + pp.y + " = " + s);
            });
        }
    }
#endif
}

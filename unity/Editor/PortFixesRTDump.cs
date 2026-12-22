// Port Fixes: dump the scenario render textures (Tools > Port Fixes > Dump scenario textures). Use in Play mode.
using System.IO;
using System.Reflection;
using System.Text;
using UnityEditor;
using UnityEngine;

public static class PortFixesRTDump
{
    [MenuItem("Tools/Port Fixes/Dump scenario textures", false, 31)]
    public static void Run()
    {
        var sb = new StringBuilder();
        string dir = Path.Combine(Directory.GetCurrentDirectory(), "PortFixes_dump");
        Directory.CreateDirectory(dir);
        var type = typeof(ScenarioConfigurationSO);
        foreach (var f in type.GetFields(BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic))
        {
            if (!typeof(Texture).IsAssignableFrom(f.FieldType)) continue;
            var tex = f.GetValue(null) as Texture;
            if (tex == null) { sb.AppendLine(f.Name + ": null"); continue; }
            sb.Append(f.Name + ": " + tex.GetType().Name + " " + tex.width + "x" + tex.height + " " + tex.graphicsFormat);
            var rt = tex as RenderTexture;
            if (rt != null) sb.Append(" randomWrite=" + rt.enableRandomWrite + " created=" + rt.IsCreated());
            sb.AppendLine();
            try { Stats(tex, sb, Path.Combine(dir, f.Name + ".png")); }
            catch (System.Exception e) { sb.AppendLine("  readback failed: " + e.Message); }
        }
        File.WriteAllText(Path.Combine(dir, "report.txt"), sb.ToString());
        Debug.Log("Port Fixes: wrote " + dir);
    }

    static void Stats(Texture tex, StringBuilder sb, string png)
    {
        int w = Mathf.Min(tex.width, 512), h = Mathf.Min(tex.height, 512);
        var tmp = RenderTexture.GetTemporary(w, h, 0, RenderTextureFormat.ARGBFloat, RenderTextureReadWrite.Linear);
        Graphics.Blit(tex, tmp);
        var prev = RenderTexture.active;
        RenderTexture.active = tmp;
        var t2 = new Texture2D(w, h, TextureFormat.RGBAFloat, false, true);
        t2.ReadPixels(new Rect(0, 0, w, h), 0, 0);
        t2.Apply();
        RenderTexture.active = prev;
        RenderTexture.ReleaseTemporary(tmp);
        var px = t2.GetPixels();
        Vector4 mn = Vector4.one * float.MaxValue, mx = Vector4.one * float.MinValue;
        int nonzero = 0, nan = 0;
        foreach (var c in px)
        {
            var v = (Vector4)c;
            if (float.IsNaN(v.x) || float.IsNaN(v.y) || float.IsNaN(v.z) || float.IsNaN(v.w)) { nan++; continue; }
            mn = Vector4.Min(mn, v); mx = Vector4.Max(mx, v);
            if (v.x != 0 || v.y != 0 || v.z != 0) nonzero++;
        }
        sb.AppendLine("  min=" + mn + " max=" + mx + " nonzeroRGB=" + nonzero + "/" + px.Length + " nan=" + nan);
        var outp = new Texture2D(w, h, TextureFormat.RGBA32, false);
        for (int i = 0; i < px.Length; i++)
        {
            var c = px[i];
            float a = c.a;
            outp.SetPixel(i % w, i / w, new Color(Norm(c.r, mn.x, mx.x), Norm(c.g, mn.y, mx.y), Norm(c.b, mn.z, mx.z), 1));
        }
        File.WriteAllBytes(png, outp.EncodeToPNG());
        Object.DestroyImmediate(t2);
        Object.DestroyImmediate(outp);
    }

    static float Norm(float v, float a, float b) { return (float.IsNaN(v) || b - a < 1e-12f) ? (v != 0 ? 1 : 0) : Mathf.Clamp01((v - a) / (b - a)); }
}

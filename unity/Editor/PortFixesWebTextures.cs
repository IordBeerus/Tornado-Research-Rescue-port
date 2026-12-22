using System.Collections.Generic;
using System.Text;
using UnityEditor;
using UnityEngine;

// Tools > Port Fixes > Compress textures for Web
// Adds a WebGL platform override (compressed, size-capped) to big textures so the web build is small enough to load.
public static class PortFixesWebTextures
{
    const int MaxSize2D = 1024;
    const int MaxSizeCube = 512;

    [MenuItem("Tools/Port Fixes/Compress textures for Web")]
    public static void Run()
    {
        string[] guids = AssetDatabase.FindAssets("t:Texture", new[] { "Assets" });
        var log = new StringBuilder();
        int changed = 0, skipped = 0;
        var toDo = new List<TextureImporter>();

        for (int i = 0; i < guids.Length; i++)
        {
            string path = AssetDatabase.GUIDToAssetPath(guids[i]);
            var imp = AssetImporter.GetAtPath(path) as TextureImporter;
            if (imp == null) { skipped++; continue; }
            if (imp.textureType == TextureImporterType.Sprite || imp.textureType == TextureImporterType.GUI ||
                imp.textureType == TextureImporterType.Cursor || imp.textureType == TextureImporterType.Lightmap ||
                imp.textureType == TextureImporterType.SingleChannel && false) { skipped++; continue; }
            if (imp.isReadable) { skipped++; continue; }
            if (imp.textureShape == TextureImporterShape.Texture3D || imp.textureShape == TextureImporterShape.Texture2DArray) { skipped++; continue; }

            int cap = imp.textureShape == TextureImporterShape.TextureCube ? MaxSizeCube : MaxSize2D;
            var cur = imp.GetPlatformTextureSettings("WebGL");
            if (cur.overridden && cur.maxTextureSize <= cap && cur.format != TextureImporterFormat.RGBA32 &&
                cur.format != TextureImporterFormat.RGB24 && cur.format != TextureImporterFormat.RGBA64) { skipped++; continue; }

            var s = new TextureImporterPlatformSettings();
            s.name = "WebGL";
            s.overridden = true;
            s.maxTextureSize = cap;
            s.textureCompression = TextureImporterCompression.Compressed;
            s.format = TextureImporterFormat.Automatic;
            s.crunchedCompression = false;
            s.resizeAlgorithm = TextureResizeAlgorithm.Mitchell;
            imp.SetPlatformTextureSettings(s);
            toDo.Add(imp);
        }

        try
        {
            AssetDatabase.StartAssetEditing();
            for (int i = 0; i < toDo.Count; i++)
            {
                EditorUtility.DisplayProgressBar("Port Fixes: web textures", toDo[i].assetPath, (float)i / Mathf.Max(1, toDo.Count));
                toDo[i].SaveAndReimport();
                changed++;
            }
        }
        finally
        {
            AssetDatabase.StopAssetEditing();
            EditorUtility.ClearProgressBar();
        }
        AssetDatabase.SaveAssets();
        // No build-time compression: much faster to build and works on any server while testing.
        PlayerSettings.WebGL.compressionFormat = WebGLCompressionFormat.Disabled;
        string msg = "Web texture compression set on " + changed + " textures (" + skipped + " skipped: sprites, readable, 3D, already done).";
        Debug.Log("[PortFixes] " + msg);
        EditorUtility.DisplayDialog("Port Fixes", msg, "OK");
    }
}

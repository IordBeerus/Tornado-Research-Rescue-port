using UnityEditor;
using UnityEngine;

// Tools > Port Fixes > Make road tile images readable (for the web map preview)
public static class PortFixesReadableTiles
{
    [MenuItem("Tools/Port Fixes/Make road tile images readable")]
    public static void Run()
    {
        int n = 0;
        foreach (string guid in AssetDatabase.FindAssets("t:RoadTileTemplateSO"))
        {
            var t = AssetDatabase.LoadAssetAtPath<RoadTileTemplateSO>(AssetDatabase.GUIDToAssetPath(guid));
            if (t == null || t.TileImage == null) continue;
            string p = AssetDatabase.GetAssetPath(t.TileImage);
            var imp = AssetImporter.GetAtPath(p) as TextureImporter;
            if (imp == null || imp.isReadable) continue;
            imp.isReadable = true;
            imp.SaveAndReimport();
            n++;
        }
        Debug.Log("[PortFixes] Made " + n + " road tile images readable.");
        EditorUtility.DisplayDialog("Port Fixes", "Made " + n + " road tile images readable.", "OK");
    }
}

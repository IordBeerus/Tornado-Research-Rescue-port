// Port Fixes: web player graphics APIs (Tools > Port Fixes > Use WebGPU + WebGL 2 fallback)
using System.Linq;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

public static class PortFixesWebSetup
{
    [MenuItem("Tools/Port Fixes/Use WebGPU + WebGL 2 fallback", false, 40)]
    public static void Run()
    {
        PlayerSettings.SetUseDefaultGraphicsAPIs(BuildTarget.WebGL, false);
        PlayerSettings.SetGraphicsAPIs(BuildTarget.WebGL, new[] { GraphicsDeviceType.WebGPU, GraphicsDeviceType.OpenGLES3 });
        // Brotli + decompression fallback so the build also runs from hosts without the right headers
        PlayerSettings.WebGL.compressionFormat = WebGLCompressionFormat.Brotli;
        PlayerSettings.WebGL.decompressionFallback = true;
        AssetDatabase.SaveAssets();
        var apis = PlayerSettings.GetGraphicsAPIs(BuildTarget.WebGL);
        string msg = "Web graphics APIs: " + string.Join(", ", apis.Select(a => a.ToString()));
        Debug.Log("Port Fixes: " + msg);
        EditorUtility.DisplayDialog("Port Fixes", msg, "OK");
    }
}

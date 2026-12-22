// Port Fixes: rendering diagnostics. Tools > Port Fixes > Diagnose rendering
// Writes PortFixes_render_diag.txt in the project folder. Also resets the Scene view layer filter if it hides layers.
using System.IO;
using System.Text;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

public static class PortFixesRenderDiag
{
    [MenuItem("Tools/Port Fixes/Diagnose rendering", false, 30)]
    public static void Run()
    {
        var sb = new StringBuilder();
        sb.AppendLine("Tools.visibleLayers = 0x" + Tools.visibleLayers.ToString("X8"));
        sb.AppendLine("Tools.lockedLayers  = 0x" + Tools.lockedLayers.ToString("X8"));
        sb.AppendLine("Pipeline (current) = " + (GraphicsSettings.currentRenderPipeline ? GraphicsSettings.currentRenderPipeline.name : "null"));
        sb.AppendLine("Pipeline (default) = " + (GraphicsSettings.defaultRenderPipeline ? GraphicsSettings.defaultRenderPipeline.name : "null"));
        sb.AppendLine("Quality level = " + QualitySettings.GetQualityLevel() + " " + QualitySettings.names[QualitySettings.GetQualityLevel()]);
        sb.AppendLine("Quality pipeline = " + (QualitySettings.renderPipeline ? QualitySettings.renderPipeline.name : "null"));
        sb.AppendLine("lodBias = " + QualitySettings.lodBias + " maximumLODLevel = " + QualitySettings.maximumLODLevel);
        sb.AppendLine("Graphics API = " + SystemInfo.graphicsDeviceType);
        for (int i = 0; i < 32; i++)
        {
            string n = LayerMask.LayerToName(i);
            if (!string.IsNullOrEmpty(n)) sb.AppendLine("  layer " + i + " = " + n);
        }
        foreach (SceneView sv in SceneView.sceneViews)
        {
            var c = sv.camera;
            sb.AppendLine("SceneView camera: cullingMask=0x" + c.cullingMask.ToString("X8") + " near=" + c.nearClipPlane + " far=" + c.farClipPlane
                + " occlusion=" + c.useOcclusionCulling + " overrideSceneCullingMask=" + c.overrideSceneCullingMask
                + " sceneCullingMask=" + sv.camera.scene.name + " drawMode=" + sv.cameraMode.drawMode
                + " fx=" + sv.sceneViewState.fxEnabled);
            try { sb.AppendLine("  layerCullDistances max=" + Max(c.layerCullDistances)); } catch { }
        }
        foreach (var cam in Camera.allCameras)
            sb.AppendLine("Camera '" + cam.name + "' cullingMask=0x" + cam.cullingMask.ToString("X8") + " enabled=" + cam.enabled);

        foreach (var go in Selection.gameObjects)
        {
            foreach (var r in go.GetComponentsInChildren<Renderer>(true))
            {
                sb.AppendLine("Renderer " + Path(r.transform) + " (" + r.GetType().Name + ")");
                sb.AppendLine("  enabled=" + r.enabled + " activeInHierarchy=" + r.gameObject.activeInHierarchy + " forceRenderingOff=" + r.forceRenderingOff
                    + " layer=" + r.gameObject.layer + " renderingLayerMask=0x" + r.renderingLayerMask.ToString("X8")
                    + " hidden(SceneVis)=" + SceneVisibilityManager.instance.IsHidden(r.gameObject)
                    + " bounds=" + r.bounds);
                var mf = r.GetComponent<MeshFilter>();
                if (mf && mf.sharedMesh)
                {
                    var m = mf.sharedMesh;
                    sb.AppendLine("  mesh " + m.name + " verts=" + m.vertexCount + " submeshes=" + m.subMeshCount + " readable=" + m.isReadable
                        + " bounds=" + m.bounds + " idx0=" + (m.subMeshCount > 0 ? m.GetIndexCount(0).ToString() : "-") + " topo=" + (m.subMeshCount > 0 ? m.GetTopology(0).ToString() : "-"));
                    for (int a = 0; a < 14; a++)
                    {
                        var attr = (VertexAttribute)a;
                        if (m.HasVertexAttribute(attr))
                            sb.AppendLine("    attr " + attr + " " + m.GetVertexAttributeFormat(attr) + "x" + m.GetVertexAttributeDimension(attr) + " stream " + m.GetVertexAttributeStream(attr));
                    }
                }
                foreach (var mat in r.sharedMaterials)
                {
                    if (!mat) { sb.AppendLine("  material: null"); continue; }
                    var sh = mat.shader;
                    sb.AppendLine("  material " + mat.name + " queue=" + mat.renderQueue + " shader=" + (sh ? sh.name : "null")
                        + " supported=" + (sh && sh.isSupported) + " passes=" + mat.passCount
                        + " keywords=" + string.Join(",", mat.shaderKeywords));
                    for (int p = 0; p < mat.passCount; p++)
                        sb.AppendLine("    pass " + p + " " + mat.GetPassName(p) + " enabled=" + mat.GetShaderPassEnabled(mat.GetPassName(p))
                            + " LightMode=" + (sh ? sh.FindPassTagValue(p, new ShaderTagId("LightMode")).name : "?"));
                }
            }
        }
        if (Tools.visibleLayers != -1)
        {
            sb.AppendLine("-> Scene view was hiding layers; reset Tools.visibleLayers to Everything.");
            Tools.visibleLayers = -1;
            SceneView.RepaintAll();
        }
        string path = System.IO.Path.Combine(Directory.GetCurrentDirectory(), "PortFixes_render_diag.txt");
        File.WriteAllText(path, sb.ToString());
        Debug.Log("Port Fixes: wrote " + path);
    }

    static float Max(float[] a) { float m = 0; if (a != null) foreach (var x in a) m = Mathf.Max(m, x); return m; }
    static string Path(Transform t) { return t.parent ? Path(t.parent) + "/" + t.name : t.name; }
}

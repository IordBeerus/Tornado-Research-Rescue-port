using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.SceneManagement;

public static class PortFixesCredit
{
    [MenuItem("Tools/Port Fixes/Replace Design Tool button with credit")]
    public static void Run()
    {
        const string path = "Assets/Scenes/CustomiseYourChase.unity";
        Scene sc = SceneManager.GetActiveScene();
        if (sc.path != path) sc = EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
        int n = 0;
        string log = "";
        foreach (var t in Resources.FindObjectsOfTypeAll<TMPro.TMP_Text>())
        {
            if (t.gameObject.scene != sc || t.text == null || !t.text.Contains("Tornado Design Tool")) continue;
            t.text = "ported by Milkdud";
            EditorUtility.SetDirty(t);
            var root = t.GetComponentInParent<Button>(true);
            GameObject go = root != null ? root.gameObject : t.gameObject;
            foreach (var mb in go.GetComponents<MonoBehaviour>())
            {
                if (mb == null) continue;
                string tn = mb.GetType().Name;
                if (tn == "LaunchExternalApplicationButton" || tn.Contains("Tooltip") || tn.Contains("ToolTip") || tn.Contains("Hover"))
                { log += tn + " "; Object.DestroyImmediate(mb); }
            }
            if (root != null) { Object.DestroyImmediate(root); log += "Button "; }
            EditorUtility.SetDirty(go);
            n++;
        }
        EditorSceneManager.MarkSceneDirty(sc);
        EditorSceneManager.SaveScene(sc);
        EditorUtility.DisplayDialog("Port Fixes", "Replaced " + n + " label(s). Removed: " + log, "OK");
    }
}

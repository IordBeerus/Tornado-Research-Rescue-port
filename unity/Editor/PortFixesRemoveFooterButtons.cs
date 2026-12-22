using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

public static class PortFixesRemoveFooterButtons
{
    [MenuItem("Tools/Port Fixes/Remove Discord + 2023 Legacy buttons")]
    public static void Run()
    {
        const string path = "Assets/Scenes/CustomiseYourChase.unity";
        Scene sc = SceneManager.GetActiveScene();
        if (sc.path != path) sc = EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
        int n = 0;
        string found = "";
        foreach (var go in Resources.FindObjectsOfTypeAll<GameObject>())
        {
            if (go.scene != sc) continue;
            if (go.name != "Discord" && go.name != "2023") continue;
            found += go.name + " (" + go.transform.parent?.name + "), ";
            go.SetActive(false);
            EditorUtility.SetDirty(go);
            n++;
        }
        EditorSceneManager.MarkSceneDirty(sc);
        EditorSceneManager.SaveScene(sc);
        EditorUtility.DisplayDialog("Port Fixes", "Hid " + n + " object(s): " + found, "OK");
    }
}

using UnityEditor;
using UnityEditor.Build;
using UnityEngine;

public static class PortFixesBranding
{
    [MenuItem("Tools/Port Fixes/Apply branding (icon, loading screen)")]
    public static void Apply()
    {
        const string iconPath = "Assets/PortFixes/Branding/GameIcon.png";
        AssetDatabase.ImportAsset(iconPath, ImportAssetOptions.ForceUpdate);
        var icon = AssetDatabase.LoadAssetAtPath<Texture2D>(iconPath);
        if (icon != null)
        {
            PlayerSettings.SetIcons(NamedBuildTarget.Unknown, new[] { icon }, IconKind.Application);
        }
        PlayerSettings.productName = "Tornado Research and Rescue";
        PlayerSettings.SplashScreen.show = false;
        PlayerSettings.SplashScreen.showUnityLogo = false;
        PlayerSettings.WebGL.template = "PROJECT:TRR";
        AssetDatabase.SaveAssets();
        EditorUtility.DisplayDialog("Port Fixes",
            "Branding applied: custom loading screen, game icon, Unity logo and 'ExportedProject' name removed.", "OK");
    }
}

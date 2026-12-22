// Port Fixes - applies patch zips found in "Port Fixes Patches" (next to the Assets folder).
// Every file in a zip is written to the same relative path inside the project. Files it replaces or deletes
// are copied to "Port Fixes Patches/backup/<zip name>/" first.
// Control files inside a zip (not extracted):
//   __portfix_delete.txt : relative paths to delete (with their .meta) before extracting
//   __portfix_retype.txt : lines "guid oldType newType" - rewrites references {.., guid: G, type: old} in all YAML assets
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEngine;

public static class PortFixesPatch
{
    static readonly string[] YamlExt = { ".unity", ".prefab", ".asset", ".mat", ".controller", ".overrideController",
        ".anim", ".playable", ".mask", ".physicMaterial", ".physicsMaterial2D", ".guiskin", ".fontsettings",
        ".lighting", ".mixer", ".renderTexture", ".flare", ".cubemap", ".spriteatlas", ".terrainlayer", ".signal", ".preset" };

    [MenuItem("Tools/Port Fixes/Apply patch zips")]
    public static void Apply()
    {
        string root = Path.GetDirectoryName(Application.dataPath);
        string dir = Path.Combine(root, "Port Fixes Patches");
        if (!Directory.Exists(dir)) { EditorUtility.DisplayDialog("Port Fixes", "No 'Port Fixes Patches' folder found.", "OK"); return; }
        var zips = Directory.GetFiles(dir, "*.zip").OrderBy(f => f).ToArray();
        string appliedList = Path.Combine(dir, "applied.txt");
        var applied = File.Exists(appliedList) ? File.ReadAllLines(appliedList).ToList() : new List<string>();
        var log = new StringBuilder();
        int files = 0;
        var retype = new List<string[]>();
        AssetDatabase.StartAssetEditing();
        try
        {
            foreach (var zip in zips)
            {
                string zname = Path.GetFileName(zip);
                if (applied.Contains(zname)) continue;
                string backup = Path.Combine(dir, "backup", Path.GetFileNameWithoutExtension(zip));
                using (var archive = ZipFile.OpenRead(zip))
                {
                    var del = archive.GetEntry("__portfix_delete.txt");
                    if (del != null)
                    {
                        using (var r = new StreamReader(del.Open()))
                        {
                            string line;
                            while ((line = r.ReadLine()) != null)
                            {
                                line = line.Trim();
                                if (line.Length == 0 || line.Contains("..")) continue;
                                foreach (var p in new[] { line, line + ".meta" })
                                {
                                    string full = Path.Combine(root, p);
                                    if (!File.Exists(full)) continue;
                                    string b = Path.Combine(backup, p);
                                    Directory.CreateDirectory(Path.GetDirectoryName(b));
                                    if (!File.Exists(b)) File.Copy(full, b);
                                    File.Delete(full);
                                    files++;
                                }
                            }
                        }
                    }
                    var rt = archive.GetEntry("__portfix_retype.txt");
                    if (rt != null)
                        using (var r = new StreamReader(rt.Open()))
                        {
                            string line;
                            while ((line = r.ReadLine()) != null)
                            {
                                var parts = line.Trim().Split(' ');
                                if (parts.Length == 3) retype.Add(parts);
                            }
                        }
                    foreach (var entry in archive.Entries)
                    {
                        if (string.IsNullOrEmpty(entry.Name) || entry.Name.StartsWith("__portfix_")) continue;
                        string rel = entry.FullName.Replace('\\', '/');
                        if (rel.Contains("..")) continue;
                        string dest = Path.Combine(root, rel);
                        if (File.Exists(dest))
                        {
                            string b = Path.Combine(backup, rel);
                            Directory.CreateDirectory(Path.GetDirectoryName(b));
                            if (!File.Exists(b)) File.Copy(dest, b);
                        }
                        Directory.CreateDirectory(Path.GetDirectoryName(dest));
                        entry.ExtractToFile(dest, true);
                        files++;
                    }
                }
                applied.Add(zname);
                log.AppendLine(zname);
            }
            if (retype.Count > 0)
            {
                int changed = Retype(Path.Combine(root, "Assets"), retype);
                log.AppendLine("References retyped in " + changed + " files");
            }
        }
        finally
        {
            AssetDatabase.StopAssetEditing();
        }
        File.WriteAllLines(appliedList, applied);
        AssetDatabase.Refresh(ImportAssetOptions.ForceUpdate);
        Debug.Log("[Port Fixes] Applied patches:\n" + log);
        EditorUtility.DisplayDialog("Port Fixes", files == 0 ? "No new patches." : "Applied " + files + " file changes from:\n" + log, "OK");
    }

    static int Retype(string assets, List<string[]> rules)
    {
        int changed = 0;
        var needles = rules.Select(r => "guid: " + r[0] + ", type: " + r[1] + "}").ToArray();
        var repl = rules.Select(r => "guid: " + r[0] + ", type: " + r[2] + "}").ToArray();
        foreach (var file in Directory.GetFiles(assets, "*.*", SearchOption.AllDirectories))
        {
            string ext = Path.GetExtension(file);
            if (!YamlExt.Contains(ext)) continue;
            var info = new FileInfo(file);
            if (info.Length > 512L * 1024 * 1024) continue;
            string tmp = file + ".portfix-tmp";
            bool any = false;
            using (var r = new StreamReader(file, new UTF8Encoding(false)))
            using (var w = new StreamWriter(tmp, false, new UTF8Encoding(false)))
            {
                string line;
                bool first = true;
                while ((line = r.ReadLine()) != null)
                {
                    if (line.IndexOf("guid: ", StringComparison.Ordinal) >= 0)
                        for (int i = 0; i < needles.Length; i++)
                            if (line.IndexOf(needles[i], StringComparison.Ordinal) >= 0) { line = line.Replace(needles[i], repl[i]); any = true; }
                    if (!first) w.Write('\n');
                    w.Write(line);
                    first = false;
                }
                w.Write('\n');
            }
            if (any) { File.Copy(tmp, file, true); changed++; }
            File.Delete(tmp);
        }
        return changed;
    }
}

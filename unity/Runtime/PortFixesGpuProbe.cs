using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

// WebGPU cannot read textures back synchronously. This keeps the latest value of a single texel
// per (texture, owner) using AsyncGPUReadback, and returns the most recent result immediately.
public static class PortFixesGpuProbe
{
    private class Slot { public float value; public bool pending; }
    private static readonly Dictionary<long, Slot> Slots = new Dictionary<long, Slot>();

    public static float SampleR(RenderTexture rt, int x, int y, Object owner)
    {
        if (rt == null || !rt.IsCreated()) return 0f;
        long key = ((long)rt.GetInstanceID() << 32) ^ (uint)(owner != null ? owner.GetInstanceID() : 0);
        if (!Slots.TryGetValue(key, out Slot slot)) { slot = new Slot(); Slots[key] = slot; }
        if (!slot.pending)
        {
            slot.pending = true;
            x = Mathf.Clamp(x, 0, rt.width - 1);
            y = Mathf.Clamp(y, 0, rt.height - 1);
            Slot s = slot;
            AsyncGPUReadback.Request(rt, 0, x, 1, y, 1, 0, 1, TextureFormat.RFloat, req =>
            {
                s.pending = false;
                if (!req.hasError)
                {
                    var data = req.GetData<float>();
                    if (data.Length > 0) s.value = data[0];
                }
            });
        }
        return slot.value;
    }
}

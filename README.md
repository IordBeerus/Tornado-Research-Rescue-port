# Tornado: Research & Rescue - WebGL / WebGPU port notes

Tools and Unity editor scripts used to port the Unity game to the web (Unity 6000.3, WebGPU with a WebGL 2 fallback). Ported by Milkdud.

**This repo contains only the port tooling. It does not contain the game's own assets, code, shaders or textures.**

## Layout
- `unity/Editor/` - editor menu scripts (Tools > Port Fixes): patch applier, web texture compression, readable road tiles, branding, footer cleanup, diagnostics.
- `unity/Runtime/` - `PortFixesGpuProbe` (async GPU readback replacement for ReadPixels, since WebGPU has no synchronous readback) and `PortFixesWebDiag`.
- `unity/WebGLTemplate/index.html` - custom loading screen template. Put your own `TemplateData/loading.jpg`, `favicon.ico` and `icon.png` next to it (not included).
- `tools/` - Python scripts used to rebuild shaders from DXBC and to convert compute-shader temporaries to integer storage (`typed_temps.py`).

## Key findings
- WebGPU has no synchronous texture readback; use `AsyncGPUReadback`.
- Browser GPU paths flush float denormals, so small integers stored as float bits become 0 (breaks integer coordinates in rebuilt compute shaders).
- Texture compression + size caps cut the build from ~1.1 GB to ~500 MB; Brotli build of the larger version failed in the browser.
- The terrain shader uses 38 textures; WebGPU allows 32.

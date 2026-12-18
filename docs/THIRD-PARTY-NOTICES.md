# Third-party software notices

Each component retains its own license. See [Model licenses](MODEL-LICENSES.md) for model code and weights. This guide identifies the main dependencies and where to find their terms. Versions can vary when setup reuses an existing installation.

## Windows installer

The application ships with the Core and WinForms assemblies and x64 loader from Microsoft's [WebView2 SDK 1.0.2903.40](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.2903.40). The application directory includes Microsoft's BSD-3-Clause license in `WebView2-LICENSE.txt` and the ANTLR and StringTemplate notices in `WebView2-NOTICE.txt`.

If needed, setup downloads the [WebView2 Evergreen Runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution) and [Visual C++ x64 Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170) directly from Microsoft. These installers have separate Microsoft terms. Check redistribution rights before including either installer in an offline package.

## Windows runtime downloads

Setup downloads or reuses the following components separately from the installer.

| Component | License and notices |
| --- | --- |
| [ComfyUI Portable 0.47.0](https://github.com/Comfy-Org/ComfyUI/releases/tag/v0.47.0) and the [Kandinsky ImageSR node pack](https://github.com/NidAll/ComfyUI-Kandinsky-ImageSR2/blob/9babb2e8287bc2fefd7b975825925318fba1414f/LICENSE) | [GNU GPL v3](https://github.com/Comfy-Org/ComfyUI/blob/v0.47.0/LICENSE). ComfyUI runs as a local service and loads custom nodes in its Python process. Embedded Python, PyTorch, CUDA libraries and other packages have their own terms. |
| [7-Zip 26.06](https://github.com/ip7z/7zip/releases/tag/26.06) | Setup uses `7zr.exe` to unpack the portable runtime. See the [upstream license file](https://github.com/ip7z/7zip/blob/26.06/DOC/License.txt). |
| Python packages installed as needed | [comfy-kitchen 0.2.42](https://pypi.org/project/comfy-kitchen/0.2.42/) (Apache-2.0), [ONNX Runtime 1.32.0](https://pypi.org/project/onnxruntime/1.32.0/) (MIT) and [OpenCV headless 5.1.0.95](https://pypi.org/project/opencv-python-headless/5.1.0.95/) (MIT wrapper, Apache-2.0 OpenCV and separate FFmpeg terms). |
| History previews | [pyvips 3.2.0](https://pypi.org/project/pyvips/3.2.0/) (MIT) uses [pyvips-binary](https://pypi.org/project/pyvips-binary/) (LGPL). Check the installed wheel for its exact version and native library notices. |
| AVIF export | [av1gpu 0.13.0](https://github.com/maddog107/av1gpu/releases/tag/v0.13.0) (BSD-2-Clause). The Windows package includes `docs/licenses/av1gpu-LICENSE.txt` and `docs/licenses/av1gpu-THIRD-PARTY-NOTICES.md`, including the libaom notice. CUDA and `nvjpeg64_12.dll` are subject to [NVIDIA's CUDA terms](https://docs.nvidia.com/cuda/eula/index.html). |

### Optional video tools

- [NVIDIA VFX nodes](https://github.com/Comfy-Org/ComfyUI_Nvidia_VFX_Nodes/blob/38d790ded00650681fa3645362efe28c8560cf40/LICENSE) (Apache-2.0) use NVIDIA's proprietary [nvidia-vfx 0.2.0.0](https://pypi.nvidia.com/nvidia-vfx/). See the software agreement, AI product terms, model license and third-party notices under `nvidia_vfx-0.2.0.0.dist-info/licenses/packaging/` in the installed Python environment.
- Video export uses an existing FFmpeg or, on desktop, the executable from [imageio-ffmpeg 0.6.0](https://pypi.org/project/imageio-ffmpeg/0.6.0/). The Python wrapper is BSD-2-Clause. [FFmpeg licensing](https://ffmpeg.org/legal.html) depends on the build and enabled codecs. Check the actual executable with `ffmpeg -L` and `ffmpeg -buildconf`. [PyAV](https://pypi.org/project/av/) and OpenCV wheels may include additional FFmpeg libraries.

## Assets and redistribution

The interface uses locally available fonts and inline SVG. No font files ship with the application. Check the rights to the underlying photographs before reusing documentation screenshots.

Before redistributing a complete installation, inventory the actual binaries and Python packages, preserve applicable notices, check source and relinking obligations for GPL and LGPL components, and review vendor and codec terms. This guide does not establish redistribution rights or guarantee legal compliance.

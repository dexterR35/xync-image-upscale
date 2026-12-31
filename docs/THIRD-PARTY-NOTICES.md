# Third-party software notices

Each component retains its own license. See [Model licenses](MODEL-LICENSES.md) for model code and weights. This guide identifies the main dependencies and where to find their terms. Setup installs the pinned versions.

## Windows installer

The application ships with the Core and WinForms assemblies and x64 loader from Microsoft's [WebView2 SDK 1.0.2903.40](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.2903.40). The application directory includes Microsoft's BSD-3-Clause license in `WebView2-LICENSE.txt` and the ANTLR and StringTemplate notices in `WebView2-NOTICE.txt`.


The installer also contains the [Python 3.13.14](https://docs.python.org/3.13/license.html) embeddable package with its license, `birefnet.py` adapted from [ComfyUI 0.47.0](https://github.com/Comfy-Org/ComfyUI/blob/v0.47.0/LICENSE) (GPL-3.0) and `flux_vae.py` from [Black Forest Labs](https://github.com/black-forest-labs/flux) (Apache-2.0).

## Windows runtime downloads

Setup downloads the following components from their publishers. The installer does not contain them.

| Component | License and notices |
| --- | --- |
| [PyTorch 2.14.1 and torchvision 0.29.1](https://pytorch.org/) for CUDA 13.0 | BSD-3-Clause for PyTorch. The wheels include CUDA libraries under [NVIDIA's CUDA terms](https://docs.nvidia.com/cuda/eula/index.html). |
| Other Python packages | `src/packages.json` lists every package, version, download location and digest. Each installed `.dist-info` folder contains its license. |
| History previews | [pyvips 3.2.0](https://pypi.org/project/pyvips/3.2.0/) (MIT) uses [pyvips-binary](https://pypi.org/project/pyvips-binary/) (LGPL). Check the installed wheel for its exact version and native library notices. |
| AVIF export | [av1gpu 0.13.0](https://github.com/maddog107/av1gpu/releases/tag/v0.13.0) (BSD-2-Clause). Its license and notices are installed next to the encoder. CUDA and `nvjpeg64_12.dll` are subject to [NVIDIA's CUDA terms](https://docs.nvidia.com/cuda/eula/index.html). |

## Assets and redistribution

The interface uses locally available fonts and inline SVG. No font files ship with the application. Check the rights to the underlying photographs before reusing documentation screenshots.

Before redistributing a complete installation, inventory the actual binaries and Python packages, preserve applicable notices, check source and relinking obligations for GPL and LGPL components, and review vendor and codec terms. This guide does not establish redistribution rights or guarantee legal compliance.

# Model licenses for Xync Upscale 1.0.5

The Windows installer and app updates contain **no model weights**. Setup downloads or reuses the selected files. See `models.json`, `video-models.json` and `install.ps1` in the release source for filenames, download locations and SHA-256 digests.

The publishers identify the following models as available for commercial use under their respective terms. This inventory covers the named versions. It offers no legal guarantee about other checkpoints, training data, input media or outputs.

## Image weights

| Model and use | Files | Published terms |
|---|---|---|
| Kandinsky ImageSR 2.0, enhancement and upscaling | `kandinsky-imagesr-2.0-bf16.safetensors` | MIT for [Kandinsky Lab’s transformer](https://huggingface.co/kandinskylab/Kandinsky-ImageSR-2.0#license) and [NidAll’s folded BF16 checkpoint](https://huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI#licensing--attribution). |
| FLUX.1 VAE, image encoding and decoding | `ae.safetensors` | Apache-2.0. The [Comfy Org file](https://huggingface.co/Comfy-Org/Lumina-Image-2/blob/main/split_files/vae/ae.safetensors) matches the [Black Forest Labs FLUX.1 schnell release](https://huggingface.co/black-forest-labs/FLUX.1-schnell). See the hash check below. |
| BiRefNet, background removal on Windows | `birefnet.safetensors` | MIT per [ZhengPeng7](https://huggingface.co/ZhengPeng7/BiRefNet) and [Comfy Org](https://huggingface.co/Comfy-Org/BiRefNet). |
| DDColor Tiny, photo colorization on Windows | `ddcolor_paper_tiny.onnx` | Apache-2.0 for [piddnad’s checkpoint](https://huggingface.co/piddnad/ddcolor_paper_tiny) and [ipsilondev’s ONNX conversion](https://huggingface.co/ipsilondev/ddcolor-onnx). |
| YuNet, face detection for Face color on Windows | `face_detection_yunet_2023mar.onnx` | [OpenCV’s model-specific MIT license](https://huggingface.co/opencv/face_detection_yunet/blob/main/LICENSE), © 2020 Shiqi Yu. |

The [FLUX.1 schnell file metadata](https://huggingface.co/api/models/black-forest-labs/FLUX.1-schnell/revision/169573f54945f633efbe126a40a5676b4228363c?blobs=true) lists the same 335,304,388 bytes and SHA-256 `afc8e28272cd15db3919bacdb6918ce9c1ed22e96cb12c4d5ed0fba823529e38` as Xync’s autoencoder. Xync does not require the FLUX.1 dev transformer.

## Optional Windows video models

| Preset | Files from [Comfy Org](https://huggingface.co/Comfy-Org/RelayVSR) | Published terms |
|---|---|---|
| RelayVSR 2× | `relayvsr_x2_lightx2v_int8_convrot.safetensors` and `relayvsr_flash_vae_x2_fp32.safetensors` | Apache-2.0 per [LightX2V](https://huggingface.co/lightx2v/RelayVSR_X2) and Comfy Org. |
| RelayVSR 4× | `relayvsr_x4_int8_convrot.safetensors` and `relayvsr_flash_vae_x4_fp32.safetensors` | Apache-2.0 per [the original RelayVSR authors](https://huggingface.co/kopper/RelayVSR) and Comfy Org. |

The RTX preset uses NVIDIA’s separately installed Video Effects SDK. NVIDIA lists [Video Super Resolution](https://catalog.ngc.nvidia.com/orgs/nvidia/maxine/collections/nvvfxvideosuperres/-), [TrueHDR](https://catalog.ngc.nvidia.com/orgs/nvidia/maxine/collections/nvvfxtruehdr/-) and [Video Frame Generation](https://catalog.ngc.nvidia.com/orgs/nvidia/maxine/collections/nvvfxvideoframegeneration/-) for commercial use. The [NVIDIA Open Model License](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/) requires a copy of the agreement and a prescribed attribution in a Notice file when redistributing the models. The SDK has its own [software agreement](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-software-license-agreement/) and [AI product terms](https://www.nvidia.com/en-us/agreements/enterprise-software/product-specific-terms-for-ai-products/). Section E limits the subscription exemption for qualifying RTX community SDKs to PCs and workstations and excludes commercial kiosks, servers and other multi-user systems.

## Code and redistribution

- Windows uses separately installed ComfyUI nodes. See [third-party notices](THIRD-PARTY-NOTICES.md) for software licenses.
- If distributing copies of MIT components, preserve their copyright and permission notices. For [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) components, include the license, retain applicable notices and NOTICE attribution, and mark modified files. Before packaging a model cache, check the exact files and supply the required notices. The app’s GPL license does not replace these terms.

## Features excluded from 1.0.5

- Earlier editions offered DeMoE deblurring. Fundación CIDAUT publishes the [checkpoint](https://huggingface.co/Cidaut/DeMoE) and [model code](https://github.com/cidautai/DeMoE/blob/main/LICENSE) under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/), which restricts commercial use and requires attribution and share-alike terms for shared adaptations. The [demo examples](https://huggingface.co/spaces/Cidaut/DeMoE/tree/main/examples) are excluded too.
- Earlier Windows editions offered RSFNet retouching. The [project README](https://github.com/Vicky0522/RSFNet#license) restricts use to academic and non-commercial purposes. Its [GPL-3.0 code license](https://github.com/Vicky0522/RSFNet/blob/main/LICENSE) and [checkpoint repository](https://huggingface.co/Vicky0522/RSFNet-models) leave commercial permission for `RSFNet_map_fivek_zas.pth` unresolved.

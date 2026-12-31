# Model licenses for Xync Upscale 2.0

The installer contains **no model weights**. The app downloads them, or setup imports them from a previous installation. See `src/models.json` in the release source for filenames, download locations and SHA-256 digests.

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

## Code and redistribution

- See [third-party notices](THIRD-PARTY-NOTICES.md) for software licenses.
- If distributing copies of MIT components, preserve their copyright and permission notices. For [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) components, include the license, retain applicable notices and NOTICE attribution, and mark modified files. Before packaging a model cache, check the exact files and supply the required notices. The app’s GPL license does not replace these terms.

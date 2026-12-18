Xync Upscale 1.0.5 is available for Windows 10 and 11 x64.

- **Update diagnostics.** If an update stops, select **View update log** to see the last step, affected file and recovery status.
- **Recovery.** Setup verifies files before and after replacing them. If recovery fails, Setup keeps the remaining backups for repair.
- **Update preferences.** Turn off startup checks during installation or repair. Manual checks remain available.
- **Image upscaling.** All three scales use Kandinsky ImageSR 2.0 BF16. A GPU with BF16 support is required. The smaller image model has been retired. Video presets are unchanged.
- **Model licensing.** Removed DeMoE deblur and RSFNet automatic retouch because of their non-commercial terms. Manual adjustments, restoration, colorization and existing results remain available. Previously downloaded weights stay on disk.
- **Open source.** The installer includes the project license, source location and third-party notices.

**Signing status** — Xync verifies in-app updates with a detached signature. This installer does not have an Authenticode signature. Signing through the [SignPath Foundation](https://signpath.org/) is planned and requires approval. If your security software blocks a file, stop and review the alert with your administrator.

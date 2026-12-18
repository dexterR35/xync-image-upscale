# Privacy policy

Xync processes images and videos on your computer. The workspace communicates with local services over loopback. Xync has no analytics upload service. Its update checks and model downloads do not send your media, local usage records or diagnostic logs to the project.

## Connections

- Setup and model installation contact the selected download providers, including [GitHub](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement), [Hugging Face](https://huggingface.co/privacy), [Python package indexes](https://policies.python.org/privacy-policy/), [Microsoft](https://privacy.microsoft.com/privacystatement) and [NVIDIA](https://www.nvidia.com/en-us/about-nvidia/privacy-policy/). These providers and their delivery networks receive normal request information such as your IP address, requested file and client identifier. WebView2, the operating system and GPU software may also use their own network services under their own privacy settings.
- The Windows desktop app requests release information from GitHub on startup by default. Windows Setup 1.0.5 lets you clear **Check GitHub for updates when Xync opens** during installation or **Repair / update**. Unattended installs can pass `--no-update-check`. Manual checks still work. Installing an update requires confirmation. Opening an external help or policy link contacts that website.

## Local data

- On Windows, media and results are in `app/input` and `app/output`. The workspace keeps preferences, cached previews, job statistics and logs locally. Browser installations use the project directory.
- Windows Setup writes `setup.log`. Desktop and engine logs may contain local paths and technical information. The Windows updater uses a separate `update.log` in the installation folder for versions, update steps, package file names, digests, error codes and recovery status. It resets after reaching about 512 KiB. Review logs before sharing them.
- Delete individual results from History or remove local copies you no longer need. Windows uninstall keeps input and output media. Copies exported elsewhere remain under your control.

Report issues through [GitHub](https://github.com/dexterR35/xync-image-upscale/issues). Issues are public. Keep personal paths, private images, access tokens and unedited logs out of reports.

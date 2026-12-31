# Privacy policy

Xync processes images on your computer. The workspace communicates with local services over loopback. Xync has no analytics upload service. Its downloads do not send your media, local usage records or diagnostic logs to the project.

## Connections

- Setup and model installation contact the selected download providers, including [GitHub](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement), [Hugging Face](https://huggingface.co/privacy), [Python package indexes](https://policies.python.org/privacy-policy/), [Microsoft](https://privacy.microsoft.com/privacystatement) and [NVIDIA](https://www.nvidia.com/en-us/about-nvidia/privacy-policy/). These providers and their delivery networks receive normal request information such as your IP address, requested file and client identifier. WebView2, the operating system and GPU software may also use their own network services under their own privacy settings.
- When it starts and every six hours, Xync Upscale asks GitHub for the list of published versions. It sends no images, settings or usage data. An update is downloaded from GitHub only when you choose it.

## Local data

- On Windows, media and results are in `app/input` and `app/output`. The workspace keeps preferences, cached previews, job statistics and logs locally.
- Setup writes a log to the Windows temporary folder. Logs in the `app` folder may contain local paths. Review logs before sharing them.
- Delete individual results from History or remove local copies you no longer need. Uninstalling keeps your input and output images and the downloaded models. Copies exported elsewhere remain under your control.

Report issues through [GitHub](https://github.com/dexterR35/xync-image-upscale/issues). Issues are public. Keep personal paths, private images, access tokens and unedited logs out of reports.

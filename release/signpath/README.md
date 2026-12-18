# Applying for Windows code signing

The [SignPath Foundation application](https://signpath.org/apply) requires maintainer review. No approval, certificate, account configuration or verdict correction is implied by these files. The [eligibility criteria](https://signpath.org/terms) also cover project reputation, control of the repository, system changes and the full distribution process.

## Application draft

Use the [application form](https://signpath.org/apply) with current public links. Enter contact details only in the form. Review the terms and data processing consent yourself.

| Field | Suggested entry |
|---|---|
| Project Name | Xync Upscale |
| Repository URL and Homepage URL | https://github.com/dexterR35/xync-image-upscale |
| Download URL | Optional. The [download section](https://github.com/dexterR35/xync-image-upscale#desktop-downloads) describes the current signing status. Leave this field blank while signing is pending if the form requires active SignPath attribution. |
| Privacy Policy URL | https://github.com/dexterR35/xync-image-upscale/blob/main/docs/PRIVACY.md |
| Wikipedia URL | Leave blank unless the project has its own English Wikipedia article. |
| Tagline | Xync Upscale restores photos and upscales images and videos locally on Windows. |
| Category | Graphics |
| Description | Xync Upscale is a Windows application for restoring photographs and improving image and video resolution. Users can compare results with the originals and export their work. Media processing runs locally on the user's own computer. |
| Reputation | Link the [release history](https://github.com/dexterR35/xync-image-upscale/releases), [automated builds](https://github.com/dexterR35/xync-image-upscale/actions/workflows/release.yml) and [public download counts](https://api.github.com/repos/dexterR35/xync-image-upscale/releases). Count only Windows installer assets and give the date. Repeat downloads and updates can be included in these counts. |
| Maintainer Type | Individual maintainer(s), if independently maintained |
| Build System | GitHub Actions |
| First Name, Last Name, Email | Use the account holder's real name and contact address. Company-backed projects require a business email. |
| Company Name | Leave blank if inapplicable. |
| Primary Discovery Channel | Select the actual source. The optional follow-up field accepts its name. |

## Technical details for review

| Topic | Details |
|---|---|
| Maintainer | [dexterR35](https://github.com/dexterR35), subject to confirmation of signing roles and MFA |
| Installation | Setup checks NVIDIA hardware. It may install Microsoft Visual C++ x64 and Edge WebView2. See [Windows installation and removal](../../windows/README.md). |
| License | [GPL-3.0-only](../../LICENSE) for Xync's own code starting with 1.0.5. See [model licenses](../../docs/MODEL-LICENSES.md) and [software notices](../../docs/THIRD-PARTY-NOTICES.md). |
| Build | [GitHub-hosted Actions](../../.github/workflows/release.yml) builds Windows x64 with .NET Framework and PowerShell from a reviewed `vX.Y.Z` or `win-vX.Y.Z` tag. Both forms publish one release at `vX.Y.Z`. |
| Requested binaries | `Xync Upscale.exe` and `Xync-Upscale-Setup-x64.exe`. When signing is enabled, Setup embeds a ZIP containing the signed desktop executable. The workflow requests signatures only for these two Xync executables. |
| User controls | Setup displays the privacy policy on request. Users can turn off startup checks for GitHub updates during installation or repair. The unattended installer accepts `--no-update-check`. Manual checks remain available. |
| Policies | [Code signing policy](../../docs/CODE-SIGNING.md) and [Privacy policy](../../docs/PRIVACY.md) |

## Before applying

1. Make the reviewed license, policies, notices and matching source publicly accessible. Check that the home and download pages display **Code signing policy**. Confirm that the roles match actual repository access, the project has no commercial dual-licensing arrangement and every team member uses MFA for GitHub and SignPath. Use the maintainer's own contact details and current public adoption figures.
2. Disclose the earlier WildFire alert for the desktop inside Windows 1.0.4. The reported SHA-256 was `ECBB31BD6FEC565A02A69AB617E2114284E23801F2C678FEF65ADAB25DDDBB0B`. Have the security administrator review the verdict and the exact build using [Palo Alto Networks' procedure](https://knowledgebase.paloaltonetworks.com/articles/en_US/Knowledge/WildFire-report-incorrect-verdict-virus-false-positive-or-false-negative). Resolve security findings before requesting a production signature. Never assume a false positive based on matching hashes.
3. Ask the Foundation to confirm its scope for this online installer. The package includes Microsoft WebView2 SDK redistributables. Setup can obtain Microsoft runtimes, ComfyUI, Python packages, CUDA components, AVIF libraries, models and optional NVIDIA VFX from upstream. Disclose proprietary dependencies and confirm which qualify as system libraries. Commercial permission for a model alone does not establish Foundation eligibility. Check rights to repository images before licensing or reusing them.
4. Review the [GitHub connector](https://docs.signpath.io/trusted-build-systems/github) with the Foundation. Link the approved project to this repository, limit the GitHub App to the repository and restrict signing to the release workflow, protected release tags and GitHub-hosted builds. Require manual approval of both requests.

## After approval

Create two [artifact configurations](https://docs.signpath.io/artifact-configuration/reference) in the approved project. Each GitHub artifact is a ZIP containing one executable at its root. Set the required [version parameter](https://docs.signpath.io/artifact-configuration/syntax#user-defined-parameters) to the numeric tag version plus `.0` for both requests. For example, either `v1.0.5` or `win-v1.0.5` supplies `1.0.5.0`. Validate both XML files in the SignPath editor.

| Configuration slug | GitHub artifact | Executable |
|---|---|---|
| [`desktop`](desktop.xml) | `unsigned-desktop` | `Xync Upscale.exe` |
| [`setup`](setup.xml) | `unsigned-setup` | `Xync-Upscale-Setup-x64.exe` |

Protect the GitHub environments with reviewers and tag rules for `v*` and `win-v*`. Keep the credentials separate.

| GitHub setting | Scope | Value |
|---|---|---|
| `SIGNPATH_API_TOKEN` | `xync-signpath` environment secret | Token for a submitter on the approved signing policy |
| `SIGNPATH_ORGANIZATION_ID`, `SIGNPATH_PROJECT_SLUG`, `SIGNPATH_POLICY_SLUG` | `xync-signpath` environment variables | Values from the approved SignPath project |
| `SIGNPATH_CERT_SHA256` | Repository variable | SHA-256 of the signer certificate’s DER bytes, 64 hex digits. Verify it independently with the provider before enabling signing and at each rotation. |
| `XYNC_SIGNPATH` | Repository variable | Set to `required` after approval and validation. Leave unset while Authenticode is disabled. Other nonempty values fail the release plan. |
| `XYNC_UPDATE_SIGNING_KEY` | `xync-releases` environment secret | Existing [Xync update key](../README.md#trust-and-access) used by the publisher |

The planning job reads `XYNC_SIGNPATH` and the packaging job reads `SIGNPATH_CERT_SHA256` outside the `xync-signpath` environment. Only upstream release tag pushes can submit signing requests. Pull requests, manual previews and forks use no SignPath credentials.

## Verify a release

1. Match both requests to the reviewed commit, workflow run, product and version. The [pinned SignPath action](https://github.com/SignPath/github-action-submit-signing-request/blob/f6fab66967157cd0cb21458b70a4dcf0d0c273eb/action.yml) waits up to one hour for each request.
2. Approve the desktop first. A fresh runner [checks the signature, timestamp, certificate, metadata and executable content](Test-Authenticode.ps1) against the original build before packaging and testing Setup.
3. Review and approve Setup. The workflow repeats the checks, calculates the final SHA-256 and passes the verified installer to the publisher for the Xync detached signature. If a required step fails, publication stops. Keep signing required during recovery.
4. Confirm the published signatures in Windows file properties and update the status and provider attribution on the policy page only once signing is active. Investigate any security alerts independently of signing status.

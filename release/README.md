# Publishing Xync Upscale for Windows

The [release workflow](../.github/workflows/release.yml) builds one stable Windows x64 release. Before tagging 1.0.5, review the [SignPath checklist and application draft](signpath/README.md) and resolve the previous security report. Authenticode remains disabled until configured. The public download link follows the latest stable release.

## Prepare and tag

Merge the reviewed source, workflow and release notes into `main` before tagging. GitHub [restricts release creation](https://docs.github.com/en/rest/releases/releases#create-a-release) when the tagged commit changes workflow files relative to the default branch. Use a higher three-part version without leading zeroes. Each component must be between 0 and 65534.

Use **one tag per version**. Both forms publish the same Windows installer at the same release URL.

| Tag pushed to the upstream repository | Published release tag |
|---|---|
| `vX.Y.Z` | `vX.Y.Z` |
| `win-vX.Y.Z` | `vX.Y.Z` |

Prefer `vX.Y.Z` when repository rules restrict tag creation. The `win-vX.Y.Z` route requires GitHub to create the corresponding `vX.Y.Z` tag at the same commit if it is missing. Xync looks for updates under `vX.Y.Z`.

To preview the package before tagging, run the [workflow](https://github.com/dexterR35/xync-image-upscale/actions/workflows/release.yml) manually on the reviewed branch. Pull requests against `main` also run the Windows tests and verify the package with a disposable signing key. Neither route publishes or submits files to SignPath.

```sh
git switch main
git pull --ff-only
git tag v1.0.5
git push origin v1.0.5
```

The publisher reads `release/notes/win-X.Y.Z.md` first, then `release/notes/X.Y.Z.md`. If both are missing, it collects recent commit subjects.

## Verification and recovery

- The Windows runner tests the queue in WebView2, checks simulated CUDA selection, verifies the installer refuses unsupported hosts and tests the actual application payload. Run `windows/build.ps1 -Test` on a supported PC for the live CUDA probe.
- With `XYNC_SIGNPATH=required`, the workflow signs and verifies the desktop executable before packaging it. It then signs and verifies Setup. Either failure stops publication. See [SignPath configuration](signpath/README.md).
- The publisher checks the final installer hash, creates the detached Xync update signature and verifies GitHub’s file digests on a draft before publishing. Check that the [release](https://github.com/dexterR35/xync-image-upscale/releases) contains `Xync-Upscale-Setup-x64.exe`, its `.sha256` and `.sig` files, and `CHANGELOG.md`. Compare the downloaded installer’s SHA-256 with the checksum, then check the public download link and update the release status.
- If an upload fails, inspect the workflow and rerun the failed publisher on the same tag while the verified artifact is available. The publisher can resume its own draft and leaves published releases unchanged. If a fix requires changing source, release a higher version. Never move a published tag.
- In-app updates preserve the installed runtime and model weights. A change that requires incompatible weights needs a full installer and a migration plan.

## Trust and access

Restrict the `xync-releases` environment to the `v*` and `win-v*` tag patterns. Only the publisher uses the environment secret `XYNC_UPDATE_SIGNING_KEY` (base64 PKCS#8 DER, RSA-3072). Keep repository write access and tag creation restricted to trusted maintainers. Anyone able to run arbitrary workflow code on a permitted release tag could use this secret.

Only the public key belongs in Git. Its DER and XML encodings must agree. Keep the original key backed up securely. Changing the key without a trusted migration will prevent existing apps from accepting updates. Never paste key material into logs or issues.

The detached signature covers the platform, version, file name, byte count and SHA-256 digest. It authenticates updates inside Xync on every release, including builds without Authenticode.

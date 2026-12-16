# Publishing Xync Upscale

Ship from a reviewed commit on `main`. Commit the app changes first, including any workflow edits. For custom release notes, include `release/notes/X.Y.Z.md` before tagging. Otherwise the publisher collects recent commit subjects for the selected platform. Use a new, higher three-part version with no leading zeroes.

| Push this tag | Builds and publishes |
|---|---|
| `v1.0.4` | Windows stable at `v1.0.4` and Mac beta for Intel and Apple Silicon at `mac-v1.0.4` |
| `win-v1.0.4` | Windows only, published at `v1.0.4` |
| `mac-v1.0.4` | Mac beta for Intel and Apple Silicon only, published at `mac-v1.0.4` |

Choose one route per release. The version comes from the tag. The two apps check their own releases. Only Windows is marked latest. The Mac app looks for a signed update on a numeric Mac tag.

```sh
git switch main
git pull --ff-only
git tag v1.0.4
git push origin v1.0.4
```

[Watch the workflow](https://github.com/dexterR35/xync-image-upscale/actions/workflows/release.yml). A regular branch push never publishes. To test before tagging, run the workflow manually on a branch. Pull requests against main also run both builds and check the packages with a disposable key. These tests run without the release key.

## Verification and recovery

- The Windows runner tests the queue in WebView2, checks simulated CUDA selection, verifies the installer refuses unsupported hosts and tests the actual application payload. Run `windows/build.ps1 -Test` on a supported PC for the live CUDA probe.
- Both Mac runners test the architecture-specific runtime, Kandinsky fixtures, model-free updates, rollback, WebKit relaunch and mounted DMGs. Metal checks run on supported devices. Test the full model on physical GPUs using the Mac guide.
- The publisher checks build hashes, signs each in-app update, uploads drafts and verifies GitHub's file digests before publication. Review the [published downloads](https://github.com/dexterR35/xync-image-upscale/releases) and compare their hashes with the release checksums.
- If a transfer fails, inspect the workflow and rerun failed jobs on the same tag. The publisher can resume its own drafts. It leaves published releases unchanged. If a fix requires changing source, release a higher version. Never move a published tag.
- Keep the installed model compatible with app-only updates. Windows updates leave the runtime and weights in place. Mac updates preserve the external Application Support model directory. Write platform-specific notes in `release/notes/mac-X.Y.Z.md` or `release/notes/win-X.Y.Z.md` to override shared notes. A new incompatible model needs a full installer and a migration plan.

## Trust and access

The `xync-releases` environment is restricted to the three release tag patterns. Only the publisher uses the environment secret `XYNC_UPDATE_SIGNING_KEY` (base64 PKCS#8 DER, RSA-3072). Keep repository write access and tag creation restricted to trusted maintainers. Anyone able to run arbitrary workflow code on a permitted release tag could use this secret.

Only the public key belongs in Git. Its DER and XML encodings must agree. Keep the original key backed up securely. Changing the key without a trusted migration will prevent existing apps from accepting updates. Never paste key material into logs or issues.

The detached signature covers the platform, version, file name, byte count and SHA-256 digest. It authenticates updates inside Xync. Windows Authenticode and Apple Developer ID notarization remain separate distribution steps. The current Windows installer may trigger SmartScreen and the Mac beta is ad hoc signed.

# Code signing policy

Xync verifies in-app updates using a project RSA-3072 public key. The detached signature binds the platform, release version, file name, size and SHA-256 digest. The public key and [verification code](https://github.com/dexterR35/xync-image-upscale/tree/main/release) are in the source repository.

**Windows Authenticode is pending.** No approval from SignPath is claimed. Until a release has a valid Authenticode signature, Windows may show an unknown publisher warning. A signature identifies the signer and protects file integrity. Report unexpected security alerts to your administrator and stop the installation while they are reviewed.

## Windows release procedure

- The repository maintainer [dexterR35](https://github.com/dexterR35) is the designated author, reviewer of external contributions and release approver. These duties include checking changes to build scripts, dependencies and workflows. Additional trusted contributors must be listed before receiving signing access.
- Signing requires MFA for GitHub and SignPath, reviewed source, a protected release tag and manual approval of each request against its exact commit and build. Only GitHub-hosted runners may build signed releases.
- The proposed signing scope is the Xync desktop executable and its setup program. Third-party binaries retain their upstream signatures and licenses. The desktop must be signed before packaging. The final installer must be signed before Xync generates checksums and detached signatures.

The following attribution is proposed for use only after approval and activation.

> Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

See the [privacy policy](PRIVACY.md), [software notices](THIRD-PARTY-NOTICES.md) and [model licenses](MODEL-LICENSES.md).

# BPI-R3 release artifacts

Use [published releases](https://github.com/openlepus/emulator/releases) for downstream adoption. A package built locally or attached to a workflow run is a candidate for emulator testing. The version in [VERSION](../VERSION) is a build target and does not establish publication.

## Semantic versioning

Follow [Semantic Versioning 2.0.0](https://semver.org/). The first release covers M0 through M2. Store `0.3.0` in [VERSION](../VERSION) and use `v0.3.0` for the Git tag and archive names. Milestones are planning targets. The changes since the last release determine the next version.

The public interface covers the documented launcher and control commands, board profile fields, port names and order, Ethernet framing, QMP socket and documented board operations, media geometry, boot selection, write persistence, supported host baseline, runtime paths and asset names. The internal QEMU object names and build cache may change. Describe any compatibility impact in the pull request and release notes.

| Change | Version decision |
| --- | --- |
| Compatible bug fix | Increment PATCH, for example 0.3.0 to 0.3.1. |
| Compatible capability or deprecation | Increment MINOR and reset PATCH, for example 0.3.1 to 0.4.0. |
| Incompatible change during 0.x development | Increment MINOR, reset PATCH and document migration and rollback. |
| First stable public interface | Release 1.0.0. From then on, incompatible changes require a MAJOR increment and reset MINOR and PATCH. |

Use the highest applicable change. Reviewers check this decision. The version tool checks formatting, exact tag identity and increasing precedence on the single mainline. A prerelease such as `0.4.0-rc.1` precedes `0.4.0` and is marked as a GitHub prerelease. This project records build metadata in `BUILD-INFO` and omits `+metadata` from release tags. Never move a released tag or replace an asset.

## Install and verify

The supported runtime is x86-64 Linux on Ubuntu 24.04 with Python 3.10 or newer, libatomic1, libfdt1, libglib2.0-0t64, libslirp0 and zlib1g. The guest is AArch64. Provide your own virtual images. The distribution contains no guest firmware or system image.

Download all three assets from the same stable GitHub Release. The example below uses v0.3.0. Compare the runtime SHA-256 with the reviewed digest before using it. Run the following in a new directory containing the assets.

```sh
sha256sum --check SHA256SUMS
tar -xzf openlepus-emulator-v0.3.0-linux-x86_64.tar.gz
cd openlepus-emulator-v0.3.0
cat BUILD-INFO
(cd build/bpi-r3 && sha256sum --check qemu-system-aarch64.sha256)
python3 tools/run.py inspect bpi-r3
python3 -m unittest discover -s tests -p test_board.py -v
python3 -m unittest discover -s tests -p test_storage.py -v
python3 -m unittest discover -s tests -p test_qmp.py -v
```

The executable is `build/bpi-r3/qemu-system-aarch64`. Use the [board guide](../boards/bpi-r3/README.md) for launcher and monitor commands. Consult [hardware coverage](hardware-coverage.md) before interpreting a virtual result as a hardware result.

## Rebuild the corresponding source

Use a separate empty directory for the source bundle. It includes the tracked project files, build and installation instructions, patches, notices and the five [verified build inputs](../sources/bundle.sha256) under `sources/vendor`. QEMU and router-emulator are filtered to exclude guest firmware and test images. The [upstream lock](../sources/qemu.sha256) preserves the original download identities. GitHub's automatic repository snapshots omit the bundled inputs. With the [build dependencies](development.md) already installed, the rebuild can run offline.

```sh
tar -xzf openlepus-emulator-v0.3.0-source.tar.gz
cd openlepus-emulator-v0.3.0
(cd sources/vendor && sha256sum --check ../bundle.sha256)
python3 tools/build.py --jobs 5 bpi-r3
python3 -m unittest discover -s tests -v
```

Both archives carry the same `BUILD-INFO` with the requested tag, exact Git commit, platform and digest of the distributed executable. A different local toolchain may produce a different executable. Preserve [upstream notices](../THIRD_PARTY_NOTICES.md) and review the linked libraries before distribution.

## Prepare a candidate

From a clean checkout, build and test with the same compiler environment used for packaging. The package command checks the source archive hashes, machine capabilities and build receipt. It writes only to the output directory and creates no tags or GitHub releases.

```sh
python3 tools/build.py --jobs 5 bpi-r3
python3 -m unittest discover -s tests -v
python3 tools/package_release.py "$(python3 tools/version.py)"
(cd dist && sha256sum --check SHA256SUMS)
```

The [workflow](../.github/workflows/emulator.yml) builds on Ubuntu 24.04. The temporary `bpi-r3-candidate` artifact contains the Linux runtime, source and SHA256SUMS together. Separate runners test the extracted runtime and rebuild the packaged source with downloads disabled. Both run without a checkout. Candidates expire after seven days.

## Publish after merge

1. Merge the reviewed change, including its intended version, into `main`. Verify a clean candidate, the source rebuild, notices, runtime dependencies and test results. For the initial release, wait for [PR #14](https://github.com/openlepus/emulator/pull/14).
2. After maintainer approval, push a new tag derived from `VERSION` on the reviewed mainline commit. For the first release, check `python3 tools/version.py --check-tag v0.3.0` before tagging. The workflow checks ancestry, version and release order. Pull requests, branch pushes and manual verification runs have no publication step.
3. The tag build bypasses the executable cache. Following successful verification, the publication job creates a GitHub Release for the existing tag with both archives and SHA256SUMS. Check all three published assets before announcing availability. If a published version needs a fix, use a new version. Never replace a released asset in place.
4. After verifying a stable release, start [OpenLepus adoption](https://github.com/openlepus/emulator/issues/8) in a separate change. Pin the stable runtime URL and SHA-256 from the release, verify cold and cached installations, and run the guest suites. Drafts, prereleases, branch snapshots and workflow artifacts are excluded. Keep the current integrated build until the first release and retain the previous known-good version for rollback.

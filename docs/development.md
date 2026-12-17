# Build and validation

## Host

Use x86-64 Linux with Python 3.10 or newer and venv, Git, curl, GNU tar, a C compiler, Make, pkg-config, Ninja and development headers for GLib, libfdt, libslirp and zlib. The project scripts use only the Python standard library. QEMU configures its own build environment. CI uses Ubuntu 24.04 and clang-18. See the [workflow](../.github/workflows/emulator.yml) for the package list.

## Checks

```sh
python3 tests/test_inventory.py
python3 tests/test_build.py
python3 tools/build.py --jobs 5 bpi-r3
python3 tools/build.py bpi-r3
python3 -m unittest discover -s tests -v
```

The first build fetches the [pinned tarballs](../sources/qemu.sha256). Each download goes through a private staging directory. Every build verifies archive hashes before use. The recipe applies hw/arm and target/arm changes in filename order, then the standalone QEMU build patch and the SD and dual-bus patches, enables Filogic and builds only the AArch64 system target. Run the second build to check reuse. The binary and its fingerprint are cached under build/bpi-r3. Use an absolute `OPENLEPUS_BUILD_DIR` without spaces or colons for the QEMU build. Set `QEMU_SYSTEM_AARCH64` to select an alternate executable for the launcher and tests.

The [source bundle](releases.md#rebuild-the-corresponding-source) supplies its own inputs under `sources/vendor`. A missing or corrupt file in this directory fails the build. In a checkout the packager verifies the upstream downloads, filters QEMU and router-emulator, then checks the [distribution lock](../sources/bundle.sha256). Uncompressed inner tar archives give these two inputs stable identities across gzip implementations. The outer source bundle compresses them together.

The build fixes Python's hash seed for QEMU's ARM decoder generator. CI rebuilds the packaged sources with the same Ubuntu toolchain and compares the executable SHA-256 against `BUILD-INFO`. Different compiler or dependency versions may still produce different executables.

The cache checks the executable digest, build inputs and machine options. CI also keys on the runner and host dependency versions. A checksum error should trigger inspection of the exact pinned source and cache entry. Do not regenerate a lock from an unverified download.

## Updating inputs

1. Check the upstream changes, supported machine options, license and authorship. Review all changes under the two selected ARM subtrees. Review patch applicability in order.
2. Change the archive revision and verified digest together. Review the retained paths in [the packager](../tools/package_release.py) and check every nested archive before updating its distribution digest. Update [third-party notices](../THIRD_PARTY_NOTICES.md) and the model inventory. Preserve the dates and provenance of modifications.
3. Use an empty build root. Test both cold build and cache reuse. Check the board and packaged runtime independently. After a [stable release](releases.md), validate the downstream system against the published archive.
4. Preserve the previous consumer pin for rollback. Share test results without disclosing images, console logs or device identities.

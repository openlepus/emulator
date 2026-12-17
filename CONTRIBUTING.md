# Contributing

Start with the [milestones](docs/plan.md) and [issues](https://github.com/openlepus/emulator/issues). Describe the specific device behavior, a reproducible check and the upstream revision. Work on a topic branch from current main. Use Conventional Commits and put issue links and evidence in the pull request. Keep main changes behind review. Follow the [release process](docs/releases.md) after merge. Publishing requires a separate maintainer decision.

Preserve the notices on imported work. For a new dependency, record its version, hash, source, license, files used and local edits in the [inventory](THIRD_PARTY_NOTICES.md). Submit generally useful model fixes upstream when practical. Keep board wiring in the board profile and application behavior in the consuming project.

Test with synthetic headers or disposable copies of private lab images. Use the checks in the README. Review both valid and rejected inputs. Exercise both boot directions for storage changes and include a negative case that would fail on the previous revision. Report untested combinations explicitly. Keep generated files out of Git. Only the release workflow may upload the runtime together with matching source and checksums. Exclude guest images, private logs and device identifiers.

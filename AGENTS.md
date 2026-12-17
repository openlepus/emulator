# Working on OpenLepus Emulator

Read README.md, CONTRIBUTING.md, docs/plan.md and the relevant board notes. Inspect the current branch, remote, index and local files before changing code. Preserve unrelated work. Fetch the latest upstream main for a new feature branch.

Track changes in GitHub issues. Review the diff and run the focused tests, then open a pull request with a Conventional Commits title. Keep the README, other documentation and GitHub contributions in English. Retain the AI development disclosure in the README. Keep commits and generated release notes free of private lab data.

Use the Python standard library for build automation, board controls and tests. Keep the tools independent of the application SDK. Keep the upstream inputs immutable and retain license notices. Keep binaries out of Git. Distribute only the reviewed runtime, matching source and checksums through the [release process](docs/releases.md). Never publish guest firmware, host-specific paths, logs, credentials or disk images. Use ignored .local/ for experiments.

Use isolated Unix sockets and expendable regular files. Never change host network settings or use physical storage as test media. Clearly distinguish simulated observations, guest checks and physical measurements.

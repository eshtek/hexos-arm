# Keeping up with the official ARM

HexOS ARM tracks the `main` branch of the [official Automatic Ripping Machine](https://github.com/automatic-ripping-machine/automatic-ripping-machine). Official releases (2.x) come from that branch. The official `3.0_devel` branch has been close to idle since April 2025, so it isn't tracked. If the official project ships v3, this decision gets revisited.

## Where the code came from

| Path | Source | Brought in at |
|---|---|---|
| repo root (ripper) | [ARM (neu)](https://github.com/uprightbass360/automatic-ripping-machine-neu), itself a fork of the official ARM | neu `main`, 673e858 (archived) |
| `components/ui` | [automatic-ripping-machine-ui](https://github.com/uprightbass360/automatic-ripping-machine-ui) | `main`, c9b513d (archived) |
| `components/contracts` | [automatic-ripping-machine-contracts](https://github.com/uprightbass360/automatic-ripping-machine-contracts) | c9ecaad, the commit neu pinned (archived) |

Neu's GPU transcoder service isn't part of this repo. The HexOS app runs the ripper without it.

## The weekly sync

The `Upstream sync` workflow runs every Monday, and anyone can start it from the Actions tab. It merges official `main` into a branch named `upstream-sync/<sha>`.

- When the merge is clean, the workflow opens a PR. A PR opened by the workflow doesn't start the tests on its own, so close and reopen it, or push to it.
- When the merge conflicts, the workflow opens or updates one issue, "Upstream ARM has changes that need porting". The issue lists the files and the upstream commits.

## Porting a conflicted merge

```bash
git remote add upstream https://github.com/automatic-ripping-machine/automatic-ripping-machine
git fetch upstream main
git checkout -b upstream-sync/<sha> origin/main
git merge upstream/main
```

Resolve each conflict by what the file is now in HexOS ARM:

- **Ripper code (`arm/ripper`, `arm/models`, `arm/services`):** Keep HexOS ARM's version and port the upstream fix into it by hand. Say in the merge commit which upstream commits were ported.
- **Upstream's Flask UI (`arm/ui`, templates):** Neu deleted it. Keep the deletion. When the upstream change fixes behaviour a user sees, port it to `components/ui` in the same PR or open an issue for it.
- **HandBrake and FFmpeg code:** Neu moved transcoding to a separate service and deleted it here. Keep the deletion.
- **Upstream CI, version bumps and `arm-dependencies`:** Keep HexOS ARM's version.

Then run the tests (`pytest test/` at the root, and the UI's tests) and open the PR.

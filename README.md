# typst-lab fonts

This repository vendors a small, reproducible font set for Typst projects.

## Repository layout

- **`main`**: tooling (`scripts/`), automation, `font-sources.json` lock/metadata, docs, licenses for non-synced bundles. It intentionally does **not** track downloaded OpenType/TTF payloads for managed families.
- **`fonts`**: the managed font artifacts only (`SourceHanSansCN/`, `SourceHanSerifSC/`, `LxgwWenKai/`, `Lora/`, `MapleMonoNF-CN/`). GitHub Actions updates this branch separately when upstream releases drift.

Consume the payloads with:

```sh
git fetch origin fonts
git checkout fonts -- \
  SourceHanSansCN SourceHanSerifSC LxgwWenKai Lora MapleMonoNF-CN
```

(or add a secondary worktree pinned to `origin/fonts`). To hydrate from upstream yourself, run `just sync-fonts`; synced directories remain untracked on `main` because of `.gitignore`, while CI publishes them on `fonts`.)

## Managed font stack

Chinese documents should use:

- Source Han Serif SC / Source Han Sans CN
- LXGW WenKai
- Maple Mono NF CN

English documents should use:

- Lora
- Source Han Serif SC / Source Han Sans CN as CJK fallback
- Maple Mono NF CN

Suggested Typst family lists:

```typst
#let zh-fonts = (
  "Source Han Serif SC",
  "Source Han Sans CN",
  "LXGW WenKai",
  "Maple Mono NF CN",
)

#let en-fonts = (
  "Lora",
  "Source Han Serif SC",
  "Source Han Sans CN",
  "Maple Mono NF CN",
)
```

## Automation

`scripts/sync-fonts.py` is the single sync entrypoint. It reads official
upstream release metadata, downloads the selected assets, replaces the managed
font directories, and writes `font-sources.json`.

```sh
just plan        # inspect upstream versions and selected assets
just sync-fonts  # download and update managed font directories
just check       # run local static checks
```

The scheduled GitHub Actions workflow runs the same sync entrypoint every week
and publishes updates: manifests on `main` and binaries on branch `fonts` when upstream assets drift.

Split commits are controlled with `FONT_ARTIFACT_BRANCH` (defaults to `fonts`). Set it to empty to revert to the legacy “single-branch” behaviour that commits binaries and manifests together on `TARGET_BRANCH`.

## Official sources

- Source Han Sans: <https://github.com/adobe-fonts/source-han-sans>
- Source Han Serif: <https://github.com/adobe-fonts/source-han-serif>
- LXGW WenKai: <https://github.com/lxgw/LxgwWenKai>
- Lora: <https://github.com/google/fonts/tree/main/ofl/lora>
- Maple Mono: <https://github.com/subframe7536/maple-font>

Existing unmanaged folders are kept as-is until they are intentionally removed
or added to the managed sync list.

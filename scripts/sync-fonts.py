# /// script
# requires-python = ">=3.13"
# ///
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "font-sources.json"
REMOTE_NAME = os.environ.get("TARGET_REMOTE", "origin")
TARGET_BRANCH = os.environ.get("TARGET_BRANCH", "main")
# When non-empty (default "fonts"), binary trees are pushed to this branch while
# manifests stay on TARGET_BRANCH only. Empty disables split mode for one-branch commits.
_FONT_ARTIFACT = os.environ.get("FONT_ARTIFACT_BRANCH", "fonts").strip()
FONT_ARTIFACT_BRANCH: str | None = _FONT_ARTIFACT or None
USER_AGENT = "typst-lab-fonts-sync/1 (+https://github.com/typst-lab/fonts)"


@dataclass(frozen=True)
class ReleaseArchive:
    id: str
    family: str
    destination: str
    repo: str
    asset_name: str | None = None
    asset_pattern: str | None = None


@dataclass(frozen=True)
class GoogleFontsFolder:
    id: str
    family: str
    destination: str
    path: str


SOURCES: tuple[ReleaseArchive | GoogleFontsFolder, ...] = (
    ReleaseArchive(
        id="source-han-sans-cn",
        family="Source Han Sans CN",
        destination="SourceHanSansCN",
        repo="adobe-fonts/source-han-sans",
        asset_name="19_SourceHanSansCN.zip",
    ),
    ReleaseArchive(
        id="source-han-serif-sc",
        family="Source Han Serif SC",
        destination="SourceHanSerifSC",
        repo="adobe-fonts/source-han-serif",
        asset_name="09_SourceHanSerifSC.zip",
    ),
    ReleaseArchive(
        id="lxgw-wenkai",
        family="LXGW WenKai",
        destination="LxgwWenKai",
        repo="lxgw/LxgwWenKai",
        asset_pattern=r"^lxgw-wenkai-v.+\.zip$",
    ),
    GoogleFontsFolder(
        id="lora",
        family="Lora",
        destination="Lora",
        path="ofl/lora",
    ),
    ReleaseArchive(
        id="maple-mono-nf-cn",
        family="Maple Mono NF CN",
        destination="MapleMonoNF-CN",
        repo="subframe7536/maple-font",
        asset_name="MapleMono-NF-CN-unhinted.zip",
    ),
)

FONT_STACKS = {
    "zh-CN": [
        "Source Han Serif SC",
        "Source Han Sans CN",
        "LXGW WenKai",
        "Maple Mono NF CN",
    ],
    "en": [
        "Lora",
        "Source Han Serif SC",
        "Source Han Sans CN",
        "Maple Mono NF CN",
    ],
}


def main() -> None:
    args = parse_args()
    plans = [plan_source(source) for source in SOURCES]

    if args.dry_run:
        print(json.dumps({"managed_fonts": plans, "font_stacks": FONT_STACKS}, indent=2))
        return

    with tempfile.TemporaryDirectory(prefix=".font-sync-", dir=ROOT) as tmp_dir:
        tmp = Path(tmp_dir)
        synced = [
            sync_source(source, plan, tmp) for source, plan in zip(SOURCES, plans, strict=True)
        ]

    write_manifest(synced)

    if args.commit or args.push:
        if FONT_ARTIFACT_BRANCH:
            commit_split(synced, push=args.push)
        else:
            changed = commit_changes_legacy(synced)
            if args.push and changed:
                git(["push", REMOTE_NAME, f"HEAD:refs/heads/{TARGET_BRANCH}"])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sync official font release assets into this repo."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch metadata and print the sync plan.",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="Prepare commits (single-branch legacy when FONT_ARTIFACT_BRANCH is unset).",
    )
    parser.add_argument(
        "--push",
        action="store_true",
        help="Push manifest/binary refs when split; otherwise push HEAD→TARGET_BRANCH.",
    )
    return parser.parse_args()


def plan_source(source: ReleaseArchive | GoogleFontsFolder) -> dict[str, Any]:
    if isinstance(source, ReleaseArchive):
        release = fetch_json(f"https://api.github.com/repos/{source.repo}/releases/latest")
        asset = find_release_asset(release, source)
        return {
            "id": source.id,
            "family": source.family,
            "destination": source.destination,
            "source": {
                "type": "github_release_asset",
                "repo": source.repo,
                "tag": release["tag_name"],
                "release_url": release["html_url"],
                "asset": asset["name"],
                "asset_url": asset["browser_download_url"],
                "asset_size": asset["size"],
                "asset_digest": asset.get("digest"),
            },
        }

    commit = fetch_json(
        f"https://api.github.com/repos/google/fonts/commits?path={source.path}&per_page=1"
    )[0]
    files = fetch_json(
        f"https://api.github.com/repos/google/fonts/contents/{source.path}?ref={commit['sha']}"
    )
    return {
        "id": source.id,
        "family": source.family,
        "destination": source.destination,
        "source": {
            "type": "google_fonts_folder",
            "repo": "google/fonts",
            "path": source.path,
            "commit": commit["sha"],
            "commit_date": commit["commit"]["committer"]["date"],
            "commit_url": commit["html_url"],
            "files": [
                {
                    "name": item["name"],
                    "download_url": item["download_url"],
                    "size": item["size"],
                }
                for item in files
                if item["type"] == "file"
            ],
        },
    }


def sync_source(
    source: ReleaseArchive | GoogleFontsFolder,
    plan: dict[str, Any],
    tmp: Path,
) -> dict[str, Any]:
    print(f"==> {source.family} -> {source.destination}")
    staging = tmp / source.destination
    staging.mkdir(parents=True)

    if isinstance(source, ReleaseArchive):
        archive = tmp / f"{source.id}.zip"
        download(plan["source"]["asset_url"], archive)
        sha256 = sha256_file(archive)
        expected = plan["source"].get("asset_digest")
        if (
            expected
            and expected.startswith("sha256:")
            and sha256 != expected.removeprefix("sha256:")
        ):
            raise RuntimeError(f"{source.id}: SHA-256 mismatch for {archive.name}")
        extract_zip(archive, staging)
        synced = {**plan, "downloaded_sha256": sha256}
    else:
        files: list[dict[str, Any]] = []
        for item in plan["source"]["files"]:
            target = staging / item["name"]
            download(item["download_url"], target)
            files.append({**item, "sha256": sha256_file(target)})
        synced = {
            **plan,
            "source": {
                **plan["source"],
                "files": files,
            },
        }

    replace_directory(staging, ROOT / source.destination)
    return synced


def find_release_asset(release: dict[str, Any], source: ReleaseArchive) -> dict[str, Any]:
    for asset in release["assets"]:
        name = asset["name"]
        if source.asset_name and name == source.asset_name:
            return asset
        if source.asset_pattern and re.match(source.asset_pattern, name):
            return asset
    expected = source.asset_name or source.asset_pattern
    raise RuntimeError(f"{source.repo}@{release['tag_name']}: missing release asset {expected!r}")


def write_manifest(synced: list[dict[str, Any]]) -> None:
    payload = {
        "schema": 1,
        "managed_fonts": synced,
        "font_stacks": FONT_STACKS,
    }
    MANIFEST.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def commit_changes_legacy(synced: list[dict[str, Any]]) -> bool:
    paths = [item["destination"] for item in synced]
    paths.append(MANIFEST.name)
    git(["add", *paths])

    result = subprocess.run(
        ["git", "diff", "--cached", "--quiet"],
        cwd=ROOT,
        check=False,
    )
    if result.returncode == 0:
        print("No managed font changes.")
        return False
    if result.returncode != 1:
        raise RuntimeError("git diff --cached --quiet failed")

    git(["commit", "-m", "chore: sync official fonts"])
    return True


def commit_split(synced: list[dict[str, Any]], *, push: bool) -> None:
    font_paths = [item["destination"] for item in synced]
    font_tree = write_tree_from_worktree_paths(font_paths)
    manifest_tree = write_tree_from_worktree_paths([MANIFEST.name])

    head = git_output(["rev-parse", "HEAD"])
    artifact_branch = FONT_ARTIFACT_BRANCH
    assert artifact_branch is not None
    remote_font_ref = f"refs/remotes/{REMOTE_NAME}/{artifact_branch}"

    font_parent: str | None = None
    remote_font_tree: str | None = None
    verify = subprocess.run(
        ["git", "rev-parse", "--verify", remote_font_ref],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if verify.returncode == 0:
        font_parent = verify.stdout.strip()
        remote_font_tree = git_output(["rev-parse", f"{font_parent}^{{tree}}"])

    font_changed = remote_font_tree is None or font_tree != remote_font_tree
    manifest_changed = manifest_bytes_differ_from_head()

    if not font_changed and not manifest_changed:
        print("No managed font or manifest changes.")
        return

    if manifest_changed:
        manifest_commit = git_output(
            ["commit-tree", manifest_tree, "-p", head, "-m", "chore: sync font manifest"]
        )
        print(f"Manifest commit {manifest_commit} (tree-only update on {TARGET_BRANCH}).")
        if push:
            git(["push", REMOTE_NAME, f"{manifest_commit}:refs/heads/{TARGET_BRANCH}"])
            print(f"Pushed manifest commit {manifest_commit} to {TARGET_BRANCH}.")

    if font_changed:
        font_cmd = ["commit-tree", font_tree]
        if font_parent:
            font_cmd.extend(["-p", font_parent])
        font_cmd.extend(["-m", "chore: sync official font binaries"])
        font_commit = git_output(font_cmd)
        print(f"Font commit {font_commit} ({artifact_branch}: managed directories only).")
        if push:
            git(["push", REMOTE_NAME, f"{font_commit}:refs/heads/{artifact_branch}"])
            print(f"Pushed font commit {font_commit} to {artifact_branch}.")


def git_output(args: list[str]) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def manifest_bytes_differ_from_head() -> bool:
    current = MANIFEST.read_bytes()
    show = subprocess.run(
        ["git", "show", f"HEAD:{MANIFEST.name}"],
        cwd=ROOT,
        check=False,
        capture_output=True,
    )
    if show.returncode != 0:
        return True
    return current != show.stdout


def write_tree_from_worktree_paths(paths: list[str]) -> str:
    fd, raw_path = tempfile.mkstemp(prefix=".git-index-", dir=ROOT)
    os.close(fd)
    index_path = Path(raw_path)
    try:
        env = {**os.environ, "GIT_INDEX_FILE": str(index_path)}
        subprocess.run(
            ["git", "read-tree", "--empty"],
            cwd=ROOT,
            env=env,
            check=True,
        )
        subprocess.run(
            ["git", "add", "-f", "--", *paths],
            cwd=ROOT,
            env=env,
            check=True,
        )
        result = subprocess.run(
            ["git", "write-tree"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            env=env,
        )
        return result.stdout.strip()
    finally:
        index_path.unlink(missing_ok=True)


def replace_directory(source: Path, destination: Path) -> None:
    backup = destination.with_name(f".{destination.name}.old")
    if backup.exists():
        shutil.rmtree(backup)
    if destination.exists():
        destination.rename(backup)
    source.rename(destination)
    if backup.exists():
        shutil.rmtree(backup)


def extract_zip(archive: Path, destination: Path) -> None:
    root = destination.resolve()
    with ZipFile(archive) as zip_file:
        for member in zip_file.infolist():
            if member.is_dir() or member.filename.startswith("__MACOSX/"):
                continue
            target = destination / member.filename
            if not target.resolve().is_relative_to(root):
                raise RuntimeError(f"Unsafe zip member: {member.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zip_file.open(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)


def download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    request = Request(url, headers=request_headers("application/octet-stream, */*"))
    with urlopen(request, timeout=120) as response, target.open("wb") as output:
        shutil.copyfileobj(response, output)


def fetch_json(url: str) -> Any:
    request = Request(url, headers=request_headers("application/vnd.github+json"))
    with urlopen(request, timeout=60) as response:
        return json.load(response)


def request_headers(accept: str) -> dict[str, str]:
    headers = {
        "Accept": accept,
        "User-Agent": USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git(args: list[str]) -> None:
    subprocess.run(["git", *args], cwd=ROOT, check=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise
    except Exception as error:
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(1) from error

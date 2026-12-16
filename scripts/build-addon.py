#!/usr/bin/env python3
"""Rebuild the add-on folder from an upstream checkout plus ./overlay.

Usage:
  build-addon.py --upstream PATH/TO/upstream/tailscale --upstream-version 0.32.0 \
                 --repository owner/repo [--out tailscale]

The generated folder is compared with what is already committed. If nothing
changed, the folder is left alone. If something changed, the version becomes
"<upstream>-tls.<n>": n restarts at 1 on a new upstream release and goes up by
one when only your overlay changed. Results go to $GITHUB_OUTPUT when set.
"""

from __future__ import annotations

import argparse
import filecmp
import os
import re
import shutil
import stat
import sys
import tempfile
from pathlib import Path

from ruamel.yaml import YAML

ROOT = Path(__file__).resolve().parent.parent
OVERLAY = ROOT / "overlay"
SUFFIX = "tls"


def fail(msg: str) -> None:
    print(f"::error::{msg}", file=sys.stderr)
    sys.exit(1)


def yaml_rt() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.width = 4096
    y.indent(mapping=2, sequence=4, offset=2)
    y.explicit_start = True
    # Keep upstream's explicit "null" values (e.g. ports: 41641/udp: null)
    y.representer.add_representer(
        type(None), lambda r, _: r.represent_scalar("tag:yaml.org,2002:null", "null")
    )
    return y


def make_executable(path: Path) -> None:
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def apply_overlay(out: Path, version: str, repository: str) -> None:
    owner = repository.split("/")[0].lower()
    repo_name = repository.split("/")[1].lower()
    y = yaml_rt()
    extra = yaml_rt().load((OVERLAY / "addon.yaml").read_text())

    # 1. Files: copy overlay rootfs on top of upstream rootfs
    shutil.copytree(OVERLAY / "rootfs", out / "rootfs", dirs_exist_ok=True)
    for script in [
        out / "rootfs/etc/s6-overlay/s6-rc.d/tls-export/run",
        out / "rootfs/etc/s6-overlay/s6-rc.d/tls-export/finish",
        out / "rootfs/etc/s6-overlay/scripts/stage2_hook_tls.sh",
    ]:
        make_executable(script)

    # 2. Dockerfile: point S6_STAGE2_HOOK at our wrapper, which calls upstream's
    dockerfile = out / "Dockerfile"
    text = dockerfile.read_text()
    hooks = re.findall(r"^ENV S6_STAGE2_HOOK=(\S+)[ \t]*$", text, flags=re.M)
    if len(hooks) != 1:
        fail(f"Expected exactly one 'ENV S6_STAGE2_HOOK=' line in upstream Dockerfile, found {len(hooks)}")
    upstream_hook = hooks[0]
    if not (out / "rootfs" / upstream_hook.lstrip("/")).is_file():
        fail(f"Upstream stage2 hook {upstream_hook} not found in rootfs")
    text = re.sub(
        r"^ENV S6_STAGE2_HOOK=\S+[ \t]*$",
        "ENV S6_STAGE2_HOOK=/etc/s6-overlay/scripts/stage2_hook_tls.sh",
        text,
        flags=re.M,
    )
    dockerfile.write_text(text)
    wrapper = out / "rootfs/etc/s6-overlay/scripts/stage2_hook_tls.sh"
    wrapper.write_text(wrapper.read_text().replace("@UPSTREAM_STAGE2_HOOK@", upstream_hook))

    # 3. config.yaml
    cfg_path = out / "config.yaml"
    cfg = y.load(cfg_path.read_text())
    for key in ("options", "schema"):
        if key not in cfg:
            fail(f"Upstream config.yaml has no '{key}' section")
        clash = set(extra[key]) & set(cfg[key])
        if clash:
            fail(f"Upstream config.yaml now defines {sorted(clash)} under '{key}', rename yours in overlay/addon.yaml")
        for k, v in extra[key].items():
            cfg[key][k] = v
    ssl_maps = [m for m in cfg.get("map", []) if isinstance(m, dict) and m.get("type") == "ssl"]
    if not ssl_maps or ssl_maps[0].get("read_only", True):
        fail("Upstream no longer maps /ssl read-write; the TLS export needs it")
    if not cfg.get("hassio_api"):
        fail("Upstream no longer enables hassio_api; bashio config access needs it")
    for k, v in extra.get("config", {}).items():
        cfg[k] = v
    cfg["version"] = version
    cfg["url"] = f"https://github.com/{repository}"
    cfg["image"] = f"ghcr.io/{owner}/{{arch}}-{repo_name}"
    with cfg_path.open("w") as fh:
        y.dump(cfg, fh)

    # 4. Translations (English only; other languages fall back to the option key)
    tr_path = out / "translations/en.yaml"
    if tr_path.is_file():
        tr = y.load(tr_path.read_text())
        conf = tr.setdefault("configuration", {})
        for k, v in extra.get("translations", {}).items():
            conf[k] = v
        with tr_path.open("w") as fh:
            y.dump(tr, fh)

    # 5. Docs
    docs = out / "DOCS.md"
    docs.write_text(docs.read_text().rstrip("\n") + "\n" + (OVERLAY / "DOCS.md").read_text())


def trees_equal(a: Path, b: Path) -> bool:
    cmp = filecmp.dircmp(a, b)
    if cmp.left_only or cmp.right_only or cmp.funny_files:
        return False
    _, mismatch, errors = filecmp.cmpfiles(a, b, cmp.common_files, shallow=False)
    if mismatch or errors:
        return False
    for name in cmp.common_files:
        if (os.stat(a / name).st_mode & 0o111) != (os.stat(b / name).st_mode & 0o111):
            return False
    return all(trees_equal(a / d, b / d) for d in cmp.common_dirs)


def current_version(out: Path) -> str | None:
    cfg = out / "config.yaml"
    if not cfg.is_file():
        return None
    return str(YAML(typ="safe").load(cfg.read_text()).get("version"))


def write_repository_yaml(repository: str) -> None:
    (ROOT / "repository.yaml").write_text(
        "---\n"
        "name: Tailscale with TLS export\n"
        f"url: https://github.com/{repository}\n"
        f"maintainer: {repository.split('/')[0]}\n"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--upstream", required=True, type=Path, help="upstream add-on folder (…/tailscale)")
    ap.add_argument("--upstream-version", required=True, help="e.g. 0.32.0 (no leading v)")
    ap.add_argument("--repository", required=True, help="owner/repo of this fork")
    ap.add_argument("--out", default=ROOT / "tailscale", type=Path)
    args = ap.parse_args()

    up_ver = args.upstream_version.lstrip("v")
    if not re.fullmatch(r"\d+\.\d+\.\d+", up_ver):
        fail(f"Unexpected upstream version '{args.upstream_version}'")
    if not (args.upstream / "config.yaml").is_file():
        fail(f"{args.upstream} does not look like the upstream add-on folder")

    old = current_version(args.out)
    m = re.fullmatch(rf"(\d+\.\d+\.\d+)-{SUFFIX}\.(\d+)", old or "")
    old_base, old_n = (m.group(1), int(m.group(2))) if m else (None, 0)

    with tempfile.TemporaryDirectory() as tmp:
        gen = Path(tmp) / "addon"
        shutil.copytree(args.upstream, gen, symlinks=True)
        # Build once with the version already committed: if that is identical
        # to what is in git, nothing changed and no release is needed.
        apply_overlay(gen, old or "0", args.repository)
        changed = old is None or old_base != up_ver or not trees_equal(gen, args.out)

        if changed:
            new_n = old_n + 1 if old_base == up_ver else 1
            version = f"{up_ver}-{SUFFIX}.{new_n}"
            shutil.rmtree(gen)
            shutil.copytree(args.upstream, gen, symlinks=True)
            apply_overlay(gen, version, args.repository)
            if args.out.exists():
                shutil.rmtree(args.out)
            shutil.copytree(gen, args.out, symlinks=True)
            write_repository_yaml(args.repository)
        else:
            version = old

    print(f"changed={'true' if changed else 'false'} version={version}")
    if gh_out := os.environ.get("GITHUB_OUTPUT"):
        with open(gh_out, "a") as fh:
            fh.write(f"changed={'true' if changed else 'false'}\nversion={version}\n")


if __name__ == "__main__":
    main()

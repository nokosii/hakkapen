#!/usr/bin/env bash
# Rebuild the locked AgentScope source archive from a fresh pinned checkout, never site-packages.
# Copied from Morari scripts/build-patched-agentscope.sh (Morari 489970794d8176d5660999554331fa94b9b18015);
# the patches under agentscope/patches/ are Morari's, unchanged.
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
root=$(cd -- "$here/.." && pwd)
upstream_dir=${1:?usage: build-patched-agentscope.sh /new/disposable/clone [output.tar.gz]}
output=${2:-"$root/service/vendor/agentscope-2.0.8+morari.1.tar.gz"}
revision=c7d8e31bfd0a2f85e67b6235bd44c09fce259106
git clone https://github.com/agentscope-ai/agentscope.git "$upstream_dir"
git -C "$upstream_dir" checkout --detach "$revision"
patches=(
  agentscope/patches/0001-pre-inbox-delivery-hook.patch
  agentscope/patches/0001-execution-lifecycle-hooks.patch
  agentscope/patches/0002-result-retention.patch
  agentscope/patches/0003-controlled-tool-lifetime.patch
  agentscope/patches/0004-failure-evidence.patch
)
for patch in "${patches[@]}"; do
  if ! git -C "$upstream_dir" apply --check "$root/$patch"; then
    echo "AgentScope patch failed: $patch on pinned revision $revision; rebase the patch before upgrading." >&2
    exit 1
  fi
  git -C "$upstream_dir" apply "$root/$patch"
done
git -C "$upstream_dir" diff --check
# A distinct package version prevents confusing the maintained build with PyPI.
sed -i 's/__version__ = "2.0.8"/__version__ = "2.0.8+morari.1"/' "$upstream_dir/src/agentscope/_version.py"
# Stable metadata and gzip header make the committed artifact byte-reproducible.
tar --sort=name --mtime='@0' --owner=0 --group=0 --numeric-owner \
  --transform='s,^,agentscope-2.0.8+morari.1/,' \
  -C "$upstream_dir" -cf - pyproject.toml README.md LICENSE src | gzip -n > "$output"
echo "Built patched AgentScope: $output"
sha256sum "$output"

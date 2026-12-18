#!/usr/bin/env bash
# Replace the vendored @aihakkalab/agent-client tarball with one packed from an agent-kits checkout
# (packages/agent-client, at its release tag agent-client-v<version>), then refresh bun.lock.
# Usage: client-sync.sh /path/to/agent-kits   (ALLOW_UNTAGGED=1 packs a checkout off the tag, for trials)
set -euo pipefail
kits=${1:?usage: client-sync.sh /path/to/agent-kits}
pkg="$kits/packages/agent-client"
[ -f "$pkg/package.json" ] || { echo "no packages/agent-client in $kits" >&2; exit 2; }
testui="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
version=$(cd "$pkg" && node -p 'require("./package.json").version')
tarball="aihakkalab-agent-client-$version.tgz"
dependency="@aihakkalab/agent-client"

if [ -n "$(git -C "$kits" status --porcelain -- packages/agent-client)" ]; then
	echo "packages/agent-client in $kits has uncommitted changes; commit or stash them first" >&2; exit 2
fi
tag=$(git -C "$kits" describe --tags --exact-match HEAD 2>/dev/null || true)
if [ "$tag" != "agent-client-v$version" ]; then
	if [ "${ALLOW_UNTAGGED:-0}" != 1 ]; then
		echo "$kits HEAD is not tagged agent-client-v$version (ALLOW_UNTAGGED=1 to pack it anyway)" >&2; exit 2
	fi
	echo "warning: packing an untagged checkout of agent-client $version" >&2
fi

(cd "$pkg" && bun install --frozen-lockfile && bun run check && bun test src && bun run build)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
(cd "$pkg" && npm pack --silent --pack-destination "$tmp" >/dev/null)

# Nothing in testui changes until the new tarball is packed and tested. bun keeps a tarball's lock entry
# (and its integrity) while the file name stays the same, so the dependency is removed and added again.
cd "$testui"
mkdir -p vendor
cp "$tmp/$tarball" "vendor/$tarball"
bun remove "$dependency" >/dev/null
bun add "$dependency@file:vendor/$tarball"
for old in vendor/aihakkalab-agent-client-*.tgz; do
	[ "$old" = "vendor/$tarball" ] || rm -- "$old"
done
echo "vendored $tarball; commit testui/vendor, package.json and bun.lock together"

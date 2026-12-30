#!/usr/bin/env bash
# build a .deb for Debian/Ubuntu from this repo
# usage: ./scripts/build-deb.sh [version] (defaults to package.json version)
# output: dist-deb/agent-harness_<version>_all.deb
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

VERSION="${1:-$(python3 -c "import json; print(json.load(open('package.json'))['version'])")}"
ARCH="all"
PKGNAME="agent-harness"
OUTDIR="dist-deb"
STAGE="$OUTDIR/${PKGNAME}_${VERSION}_${ARCH}"

echo "[deb] building $PKGNAME $VERSION for $ARCH"

# need node + npm to compile
if ! command -v node >/dev/null 2>&1; then
  echo "[deb] node not found, need Node >=20 (see https://nodejs.org or NodeSource for Ubuntu)" >&2
  exit 1
fi
if ! command -v npm >/dev/null 2>&1; then
  echo "[deb] npm not found" >&2
  exit 1
fi

# install deps + compile (uses dev typescript, same as brew)
if [ ! -d node_modules ]; then
  echo "[deb] npm install..."
  npm install --no-audit --no-fund
fi
echo "[deb] npm run build..."
npm run build

# check dist exists
if [ ! -f dist/harness/cli.js ]; then
  echo "[deb] dist/harness/cli.js missing after build" >&2
  exit 1
fi
# quick smoke test with plain node (like brew test does)
node dist/harness/cli.js --version
node dist/harness/cli.js doctor

rm -rf "$STAGE"
mkdir -p "$STAGE/DEBIAN"
mkdir -p "$STAGE/usr/lib/agent-harness"
mkdir -p "$STAGE/usr/bin"
mkdir -p "$STAGE/usr/share/doc/agent-harness"

# control file
cat > "$STAGE/DEBIAN/control" <<CONTROL
Package: agent-harness
Version: $VERSION
Section: utils
Priority: optional
Architecture: $ARCH
Maintainer: TheElephantCoder
Depends: nodejs (>= 20) | node (>= 20), git, bash, python3
Recommends: pipx
Description: Project context and memory for coding tools
 Search tracked code, estimate context costs and maintain project notes.
 Run harness adapter list for supported tool configurations.
CONTROL

# Use the same allowlist as npm, including the shared Python helpers.
PACK_DIR=$(mktemp -d)
trap 'rm -rf "$PACK_DIR"' EXIT
npm pack --ignore-scripts --silent --pack-destination "$PACK_DIR"
tar -xzf "$PACK_DIR"/*.tgz --strip-components=1 -C "$STAGE/usr/lib/agent-harness"

# wrapper in /usr/bin that calls node on the compiled JS
cat > "$STAGE/usr/bin/harness" <<WRAPPER
#!/usr/bin/env bash
# harness wrapper installed by agent-harness .deb
set -euo pipefail
exec /usr/bin/node /usr/lib/agent-harness/dist/harness/cli.js "\$@"
WRAPPER
chmod 755 "$STAGE/usr/bin/harness"
chmod 755 "$STAGE/usr/lib/agent-harness/dist/harness/cli.js" 2>/dev/null || true

# docs
cp README.md "$STAGE/usr/share/doc/agent-harness/"
cp LICENSE "$STAGE/usr/share/doc/agent-harness/copyright" 2>/dev/null || true

# perms
find "$STAGE" -type d -exec chmod 755 {} \;
find "$STAGE/usr/lib/agent-harness" -type f -exec chmod 644 {} \;
chmod 755 "$STAGE/usr/bin/harness"
chmod 755 "$STAGE/usr/lib/agent-harness/dist/harness/cli.js"
find "$STAGE/usr/lib/agent-harness" -name "*.sh" -type f -exec chmod 755 {} +
node "$STAGE/usr/lib/agent-harness/dist/harness/cli.js" doctor

mkdir -p "$OUTDIR"
dpkg-deb --build "$STAGE" "$OUTDIR/${PKGNAME}_${VERSION}_${ARCH}.deb"
echo "[deb] built $OUTDIR/${PKGNAME}_${VERSION}_${ARCH}.deb"
ls -lh "$OUTDIR/${PKGNAME}_${VERSION}_${ARCH}.deb"
# quick lint if available
if command -v lintian >/dev/null 2>&1; then
  lintian "$OUTDIR/${PKGNAME}_${VERSION}_${ARCH}.deb" || true
fi

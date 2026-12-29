#!/bin/bash
# Builds and installs LocalMaxxer on an Intel Mac with an NVIDIA card running xnu-nvg.
# Everything it downloads (Rust, Node, glslang, ~1.5 GB with the build) stays in LMX_WORK.
set -euo pipefail
main() {
REPO=${LMX_REPO:-TheFormidable/LocalMaxxer}
BRANCH=${LMX_BRANCH:-mac-intel-nvidia}
WORK=${LMX_WORK:-$HOME/xnu-nvg-work/localmaxxer}
DEST=${LMX_DEST:-$HOME/Desktop/Motores}
GLSLANG=16.6.0
GLSLANG_SHA256=4f8c05f2888a73ed0b7b274bc524af9130e09ae94b43c0f3f9ed83cfae852834
die() { echo "mac-intel: $*" >&2; exit 1; }
[ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = x86_64 ] || die "es solo para Mac Intel (x86_64)"
[ -f /Library/GPUBundles/xnu-nvg-vk/libvulkan.1.dylib ] || die "falta el Vulkan de xnu-nvg: en el clon de xnu-nvg, sudo tools/vulkan-apps.sh --install"
xcode-select -p >/dev/null 2>&1 || die "faltan las Command Line Tools: xcode-select --install"
mkdir -p "$WORK/tools" "$DEST"
cd "$WORK"
get() { curl -fL --retry 3 -sS "$1" -o "$2"; }
sum_ok() { [ "$(shasum -a 256 "$2" | cut -d' ' -f1)" = "$1" ] || die "no cuadra la suma de $2"; }

echo "== Fuente"
if [ -d src/.git ]; then git -C src fetch -q origin "$BRANCH" && git -C src checkout -q -B "$BRANCH" FETCH_HEAD
else git clone -q --depth 1 -b "$BRANCH" "https://github.com/$REPO" src; fi

export RUSTUP_HOME="$WORK/tools/rustup" CARGO_HOME="$WORK/tools/cargo"
if [ ! -x "$CARGO_HOME/bin/cargo" ]; then
  echo "== Rust"
  u=https://static.rust-lang.org/rustup/dist/x86_64-apple-darwin/rustup-init
  get "$u" tools/rustup-init
  get "$u.sha256" tools/rustup-init.sha256
  sum_ok "$(cut -d' ' -f1 tools/rustup-init.sha256)" tools/rustup-init
  chmod +x tools/rustup-init
  tools/rustup-init -y --no-modify-path --profile minimal >/dev/null
fi
if [ ! -x tools/node/bin/node ]; then
  echo "== Node"
  u=https://nodejs.org/dist/latest-v22.x
  get "$u/SHASUMS256.txt" tools/node.sums
  f=$(awk '/darwin-x64\.tar\.gz$/{print $2}' tools/node.sums)
  get "$u/$f" "tools/$f"
  sum_ok "$(awk -v f="$f" '$2==f{print $1}' tools/node.sums)" "tools/$f"
  mkdir -p tools/node && tar -xzf "tools/$f" -C tools/node --strip-components 1
fi
if [ ! -x tools/glslang/bin/glslang ]; then
  echo "== glslang"
  get "https://github.com/KhronosGroup/glslang/releases/download/$GLSLANG/glslang-$GLSLANG-macos-universal-release.tar.gz" tools/glslang.tgz
  sum_ok "$GLSLANG_SHA256" tools/glslang.tgz
  mkdir -p tools/glslang && tar -xzf tools/glslang.tgz -C tools/glslang
  [ -x tools/glslang/bin/glslang ] || mv tools/glslang/*/* tools/glslang/
fi

echo "== Compilar y empaquetar (varios minutos)"
export PATH="$CARGO_HOME/bin:$WORK/tools/node/bin:$PATH" npm_config_cache="$WORK/tools/npm"
export LMX_GLSLANG="$WORK/tools/glslang/bin/glslang" LMX_APP_ONLY=1 LMX_OUT="$WORK/out"
/bin/bash src/scripts/package-macos.sh

new="$WORK/out/LocalMaxxer.app" app="$DEST/LocalMaxxer.app"
if [ -e "$app" ]; then
  [ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$app/Contents/Info.plist" 2>/dev/null)" = org.localmaxxer.app ] || die "$app existe y no es LocalMaxxer"
  rm -rf "$app"
fi
ditto "$new" "$app"
echo "== Listo: $app (doble clic)"
open "$app" || true
}
main </dev/null

#!/usr/bin/env bash
# One-shot environment setup for Ubuntu 22.04 / 24.04 (WSL2, a VM, or bare metal).
#
#   bash setup/install_wsl.sh            # everything (system packages, formatters, Python venv)
#   bash setup/install_wsl.sh --python   # only the Python venv (enough for tokenizers/analysis)
#   bash setup/install_wsl.sh --no-ocaml # skip the slow opam/ocamlformat build
#
# Safe to re-run: every step checks whether its tool is already there. A failing formatter
# step does not stop the others; a summary at the end lists anything that failed.
#
# Formatters whose output could differ between Ubuntu releases are pinned independently of
# the distribution (Node/prettier, clang-format, ormolu, google-java-format, ktlint, csharpier,
# rufo), so token counts are the same on 22.04 and 24.04.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS="$ROOT/tools"
mkdir -p "$TOOLS/bin" "$TOOLS/node"
NODE_VERSION="${NODE_VERSION:-20.18.1}"
GJF_VERSION="${GJF_VERSION:-1.24.0}"
KTLINT_VERSION="${KTLINT_VERSION:-1.5.0}"
CSHARPIER_VERSION="${CSHARPIER_VERSION:-1.0.1}"
PRETTIER_VERSION="${PRETTIER_VERSION:-3.3.3}"
PRETTIER_PHP_VERSION="${PRETTIER_PHP_VERSION:-0.22.2}"
RUFO_VERSION="${RUFO_VERSION:-0.18.0}"
OCAMLFORMAT_VERSION="${OCAMLFORMAT_VERSION:-0.29.0}"
ORMOLU_VERSION="${ORMOLU_VERSION:-0.7.7.0}"
RUST_VERSION="${RUST_VERSION:-1.83.0}"
PY_WANT="${PY_WANT:-3.12}"

ONLY_PY=0; NO_OCAML=0
for a in "$@"; do
  case "$a" in
    --python) ONLY_PY=1 ;;
    --no-ocaml) NO_OCAML=1 ;;
    *) echo "unknown option $a"; exit 2 ;;
  esac
done

SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
have() { command -v "$1" >/dev/null 2>&1; }
step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
FAILED=()
run() {  # run <label> <function>: keep going if one tool fails
  local label="$1"; shift
  step "$label"
  ( set -e; "$@" )   # not inside `if`: bash ignores set -e there
  if [ $? -ne 0 ]; then
    printf '\033[1;31m!! %s failed (continuing)\033[0m\n' "$label"
    FAILED+=("$label")
  fi
}

# --------------------------------------------------------------------------- Python
pick_python() {  # first interpreter >= 3.12 on PATH (numpy 2.5 needs 3.12)
  for p in python3.13 python3.12 python3; do
    if have "$p" && "$p" -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
      echo "$p"; return 0
    fi
  done
  return 1
}

python_env() {
  if [ -x "$ROOT/.venv/bin/python" ] && ! "$ROOT/.venv/bin/python" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
    echo "existing .venv uses Python < 3.12; recreating it"
    rm -rf "$ROOT/.venv"
  fi
  if [ ! -x "$ROOT/.venv/bin/python" ]; then
    if PY="$(pick_python)"; then
      "$PY" -m venv "$ROOT/.venv"
    else
      # Ubuntu 22.04 ships Python 3.10: fetch a standalone CPython with uv instead.
      echo "no Python >= 3.12 found; installing Python $PY_WANT with uv"
      have uv || curl -LsSf https://astral.sh/uv/install.sh | sh
      export PATH="$HOME/.local/bin:$PATH"
      uv venv --seed --python "$PY_WANT" "$ROOT/.venv"
    fi
  fi
  "$ROOT/.venv/bin/python" -m pip install -q --upgrade pip
  "$ROOT/.venv/bin/python" -m pip install -q -r "$ROOT/requirements.txt"
  "$ROOT/.venv/bin/python" -m pip install -q -e "$ROOT"
  "$ROOT/.venv/bin/python" --version
}

if [ "$ONLY_PY" = 1 ]; then step "Python virtual environment (.venv)"; ( set -e; python_env ); exit $?; fi

# --------------------------------------------------------------------------- system packages
step "System packages (apt)"
$SUDO apt-get update -y || exit 1
$SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  build-essential git curl wget unzip xz-utils ca-certificates pkg-config \
  python3 python3-venv python3-dev python3-pip \
  openjdk-21-jre-headless golang-go \
  ruby ruby-dev racket dotnet-sdk-8.0 \
  libssl-dev opam m4 bubblewrap || exit 1

# Python first: clang-format is pinned through PyPI (requirements.txt).
run "Python virtual environment (.venv)" python_env

# --------------------------------------------------------------------------- Node.js (pinned binary)
install_node_rt() {
  if [ ! -x "$TOOLS/nodejs/bin/node" ]; then
    curl -fL -o "$TOOLS/node.tar.xz" "https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-linux-x64.tar.xz"
    rm -rf "$TOOLS/nodejs" && mkdir -p "$TOOLS/nodejs"
    tar -xJf "$TOOLS/node.tar.xz" -C "$TOOLS/nodejs" --strip-components=1
    rm -f "$TOOLS/node.tar.xz"
  fi
  "$TOOLS/nodejs/bin/node" --version
}
run "Node.js $NODE_VERSION (tools/nodejs)" install_node_rt
export PATH="$TOOLS/nodejs/bin:$PATH"

# --------------------------------------------------------------------------- JS / TS / PHP: prettier
install_prettier() {
  ( cd "$TOOLS/node"
    [ -f package.json ] || echo '{"private":true}' > package.json
    npm install --no-audit --no-fund "prettier@$PRETTIER_VERSION" "@prettier/plugin-php@$PRETTIER_PHP_VERSION" )
  "$TOOLS/node/node_modules/.bin/prettier" --version
}
run "prettier $PRETTIER_VERSION + @prettier/plugin-php" install_prettier

# --------------------------------------------------------------------------- Java: google-java-format
install_gjf() {
  GJF_JAR="$TOOLS/google-java-format-$GJF_VERSION-all-deps.jar"
  [ -f "$GJF_JAR" ] || curl -fL -o "$GJF_JAR" \
    "https://github.com/google/google-java-format/releases/download/v$GJF_VERSION/google-java-format-$GJF_VERSION-all-deps.jar"
  cat > "$TOOLS/bin/google-java-format" <<EOF
#!/usr/bin/env bash
exec java --add-exports=jdk.compiler/com.sun.tools.javac.api=ALL-UNNAMED \
  --add-exports=jdk.compiler/com.sun.tools.javac.code=ALL-UNNAMED \
  --add-exports=jdk.compiler/com.sun.tools.javac.file=ALL-UNNAMED \
  --add-exports=jdk.compiler/com.sun.tools.javac.parser=ALL-UNNAMED \
  --add-exports=jdk.compiler/com.sun.tools.javac.tree=ALL-UNNAMED \
  --add-exports=jdk.compiler/com.sun.tools.javac.util=ALL-UNNAMED \
  -jar "$GJF_JAR" "\$@"
EOF
  chmod +x "$TOOLS/bin/google-java-format"
}
run "google-java-format $GJF_VERSION" install_gjf

# --------------------------------------------------------------------------- Kotlin: ktlint
install_ktlint() {
  if [ ! -x "$TOOLS/bin/ktlint" ]; then
    curl -fL -o "$TOOLS/bin/ktlint" "https://github.com/pinterest/ktlint/releases/download/$KTLINT_VERSION/ktlint"
    chmod +x "$TOOLS/bin/ktlint"
  fi
}
run "ktlint $KTLINT_VERSION" install_ktlint

# --------------------------------------------------------------------------- Rust: rustfmt (pinned toolchain)
install_rustfmt() {
  # Ubuntu 22.04's rustfmt package cannot load librustc_driver; use a private rustup toolchain.
  export RUSTUP_HOME="$TOOLS/rustup" CARGO_HOME="$TOOLS/cargo"
  if [ ! -x "$CARGO_HOME/bin/rustfmt" ]; then
    curl -fsSL https://sh.rustup.rs | sh -s -- -y --no-modify-path --profile minimal \
      --default-toolchain "$RUST_VERSION" -c rustfmt
  fi
  cat > "$TOOLS/bin/rustfmt" <<EOF
#!/usr/bin/env bash
RUSTUP_HOME="$RUSTUP_HOME" CARGO_HOME="$CARGO_HOME" exec "$CARGO_HOME/bin/rustfmt" "\$@"
EOF
  chmod +x "$TOOLS/bin/rustfmt"
  "$TOOLS/bin/rustfmt" --version
}
run "rustfmt (Rust $RUST_VERSION)" install_rustfmt

# --------------------------------------------------------------------------- Haskell: ormolu (pinned binary)
install_ormolu() {
  if [ ! -x "$TOOLS/bin/ormolu" ] || ! "$TOOLS/bin/ormolu" --version | grep -q "$ORMOLU_VERSION"; then
    curl -fL -o "$TOOLS/ormolu.zip" \
      "https://github.com/tweag/ormolu/releases/download/$ORMOLU_VERSION/ormolu-x86_64-linux.zip"
    unzip -o -q "$TOOLS/ormolu.zip" -d "$TOOLS/bin" && rm -f "$TOOLS/ormolu.zip"
    chmod +x "$TOOLS/bin/ormolu"
  fi
  "$TOOLS/bin/ormolu" --version | head -1
}
run "ormolu $ORMOLU_VERSION" install_ormolu

# --------------------------------------------------------------------------- Ruby: rufo
install_rufo() {
  export GEM_HOME="$TOOLS/gems"
  [ -x "$GEM_HOME/bin/rufo" ] || gem install --no-document -v "$RUFO_VERSION" rufo
  cat > "$TOOLS/bin/rufo" <<EOF
#!/usr/bin/env bash
GEM_HOME="$GEM_HOME" exec "$GEM_HOME/bin/rufo" "\$@"
EOF
  chmod +x "$TOOLS/bin/rufo"
}
run "rufo $RUFO_VERSION" install_rufo

# --------------------------------------------------------------------------- C#: csharpier
install_csharpier() {
  export DOTNET_CLI_TELEMETRY_OPTOUT=1
  [ -x "$TOOLS/bin/csharpier" ] || dotnet tool install csharpier --version "$CSHARPIER_VERSION" --tool-path "$TOOLS/bin"
}
run "csharpier $CSHARPIER_VERSION" install_csharpier

# --------------------------------------------------------------------------- Racket: raco fmt
install_raco_fmt() {
  # `raco pkg install` exits non-zero when only the documentation index fails to build
  # (common with Ubuntu 22.04's Racket 8.2); what matters is that `raco fmt` runs afterwards.
  raco fmt --help >/dev/null 2>&1 && return 0
  raco pkg install --auto --batch --no-docs fmt || true
  raco fmt --help >/dev/null 2>&1 && return 0
  # Fallback when Racket's own HTTPS client fails (old Racket + OpenSSL 3, proxies):
  # fetch the sources with git and install them from local directories.
  local src="$TOOLS/racket-src"
  mkdir -p "$src"
  [ -d "$src/fmt" ] || git clone -q --depth 1 https://github.com/sorawee/fmt "$src/fmt"
  [ -d "$src/pretty-expressive" ] || git clone -q --depth 1 https://github.com/sorawee/pretty-expressive "$src/pretty-expressive"
  ( cd "$src" && raco pkg install --batch --no-docs --type dir --deps search-auto --copy \
      ./pretty-expressive/pretty-expressive-lib ./pretty-expressive/pretty-expressive ./fmt ) || true
  raco fmt --help >/dev/null 2>&1
}
run "raco fmt" install_raco_fmt

# --------------------------------------------------------------------------- OCaml: ocamlformat via opam
install_ocamlfmt() {
  export OPAMYES=1 OPAMROOT="${OPAMROOT:-$HOME/.opam}"
  [ -d "$OPAMROOT" ] || opam init --disable-sandboxing --bare -y
  opam switch list -s 2>/dev/null | grep -qx default || opam switch create default ocaml-base-compiler.5.1.1 -y
  eval "$(opam env --switch=default)"
  have ocamlformat || opam install -y "ocamlformat.${OCAMLFORMAT_VERSION}"
  ln -sf "$(opam var bin --switch=default)/ocamlformat" "$TOOLS/bin/ocamlformat"
}
if [ "$NO_OCAML" = 0 ]; then run "ocamlformat (opam; ~15 min the first time)" install_ocamlfmt; fi

# --------------------------------------------------------------------------- summary
echo
if [ ${#FAILED[@]} -eq 0 ]; then
  step "Done. Check everything with:"
else
  printf '\033[1;31mThese steps failed: %s\033[0m\n' "${FAILED[*]}"
  echo "Re-run this script to retry them (finished steps are skipped). Then check with:"
fi
echo "  source .venv/bin/activate && python -m tokentax doctor"
[ ${#FAILED[@]} -eq 0 ]

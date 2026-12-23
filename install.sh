#!/bin/sh
# Install or update anime-jp and all of its prerequisites (everything except the
# Jimaku API token). Supports Linux (apt-get, dnf, pacman) and macOS (Homebrew).
set -eu

REPO_URL="${ANIME_JP_REPO:-git+https://github.com/vaibhavrohilla-03/anime-jp.git}"
UV_PYTHON="${ANIME_JP_PYTHON:-3.12}"
LOCAL_BIN="$HOME/.local/bin"
export PATH="$LOCAL_BIN:$PATH"

log() { printf '==> %s\n' "$*"; }
warn() { printf 'anime-jp installer: warning: %s\n' "$*" >&2; }
die() { printf 'anime-jp installer: %s\n' "$*" >&2; exit 1; }

OS="$(uname -s)"
SUDO=""
PM=""

if [ "$OS" = "Linux" ]; then
    if [ "$(id -u)" -ne 0 ]; then
        command -v sudo >/dev/null 2>&1 || die "root or sudo is required to install system packages (fzf, mpv, ffmpeg)."
        SUDO="sudo"
        $SUDO -v || die "sudo authentication failed"
    fi
    if command -v apt-get >/dev/null 2>&1; then
        PM=apt
    elif command -v dnf >/dev/null 2>&1; then
        PM=dnf
    elif command -v pacman >/dev/null 2>&1; then
        PM=pacman
    else
        die "unsupported Linux distribution (no apt-get, dnf or pacman). Install fzf, mpv, ffmpeg and curl manually, then rerun this script."
    fi
elif [ "$OS" = "Darwin" ]; then
    PM=brew
else
    die "unsupported OS '$OS'. On Windows run install.ps1 in PowerShell; otherwise use Docker (https://github.com/vaibhavrohilla-03/anime-jp#docker)."
fi

ensure_brew() {
    if ! command -v brew >/dev/null 2>&1; then
        for candidate in /opt/homebrew/bin/brew /usr/local/bin/brew; do
            if [ -x "$candidate" ]; then
                eval "$("$candidate" shellenv)"
                break
            fi
        done
    fi
    if ! command -v brew >/dev/null 2>&1; then
        log "Installing Homebrew (may ask for your password)..."
        NONINTERACTIVE=1 /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" </dev/null
        for candidate in /opt/homebrew/bin/brew /usr/local/bin/brew; do
            if [ -x "$candidate" ]; then
                eval "$("$candidate" shellenv)"
                break
            fi
        done
    fi
    command -v brew >/dev/null 2>&1 || die "Homebrew installation failed"
}

install_system_packages() {
    case "$PM" in
        brew)
            ensure_brew
            log "Installing fzf, mpv, ffmpeg and Node.js with Homebrew..."
            brew install fzf mpv ffmpeg node
            ;;
        apt)
            log "Installing system packages with apt-get (sudo may ask for your password)..."
            $SUDO env DEBIAN_FRONTEND=noninteractive apt-get update -y
            $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
                ca-certificates curl gzip tar fzf mpv
            if ! $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ffmpeg; then
                warn "could not install ffmpeg; --embedded detection needs ffprobe"
            fi
            if ! $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends xclip wl-clipboard; then
                warn "could not install xclip/wl-clipboard; picker copy falls back to OSC 52"
            fi
            ;;
        dnf)
            log "Installing system packages with dnf (sudo may ask for your password)..."
            $SUDO dnf install -y ca-certificates curl gzip tar fzf
            if ! $SUDO dnf install -y mpv; then
                die "could not install mpv with dnf (on Fedora it may need RPM Fusion Free: https://rpmfusion.org/Configuration)"
            fi
            if ! $SUDO dnf install -y ffmpeg; then
                $SUDO dnf install -y ffmpeg-free || warn "could not install ffmpeg/ffprobe"
            fi
            $SUDO dnf install -y xclip wl-clipboard || warn "could not install xclip/wl-clipboard; picker copy falls back to OSC 52"
            ;;
        pacman)
            log "Installing system packages with pacman (sudo may ask for your password)..."
            $SUDO pacman -S --needed --noconfirm ca-certificates curl gzip tar fzf mpv ffmpeg xclip wl-clipboard
            ;;
    esac
    command -v fzf >/dev/null 2>&1 || die "fzf was not installed"
    command -v mpv >/dev/null 2>&1 || die "mpv was not installed"
}

node_major() {
    node -p 'process.versions.node.split(".")[0]' 2>/dev/null || printf '0'
}

ensure_node() {
    if command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1; then
        major="$(node_major)"
        if [ "$major" -ge 22 ] 2>/dev/null; then
            return
        fi
        if [ "$OS" = "Darwin" ]; then
            log "Upgrading Node.js (found v$major, need >= 22) with Homebrew..."
            brew upgrade node || brew install node
            hash -r 2>/dev/null || true
            major="$(node_major)"
            [ "$major" -ge 22 ] 2>/dev/null || die "Node.js >= 22 is required (found $(node --version))"
            return
        fi
    fi

    if [ "$OS" = "Darwin" ]; then
        brew install node
        hash -r 2>/dev/null || true
        command -v node >/dev/null 2>&1 || die "Node.js installation failed"
        command -v npm >/dev/null 2>&1 || die "npm is not available after installing Node.js"
        major="$(node_major)"
        [ "$major" -ge 22 ] 2>/dev/null || die "Node.js >= 22 is required (found $(node --version))"
        return
    fi

    # Linux: use the official Node.js 22 tarball in ~/.local, independent of distro packages.
    case "$(uname -m)" in
        x86_64|amd64) node_arch=x64 ;;
        aarch64|arm64) node_arch=arm64 ;;
        armv7l) node_arch=armv7l ;;
        *) die "unsupported CPU architecture '$(uname -m)' for Node.js; install Node.js >= 22 manually and rerun." ;;
    esac
    log "Installing Node.js 22 into $HOME/.local/opt (no apt/dnf Node.js needed)..."
    base="https://nodejs.org/dist/latest-v22.x"
    shasums="$(curl -fsSL "$base/SHASUMS256.txt")" || die "could not download Node.js checksums"
    filename="$(printf '%s\n' "$shasums" | awk -v suffix="linux-$node_arch.tar.gz" '$2 ~ suffix"$" {print $2; exit}')"
    [ -n "$filename" ] || die "could not find a Node.js 22 download for linux-$node_arch"
    expected="$(printf '%s\n' "$shasums" | awk -v f="$filename" '$2 == f {print $1; exit}')"
    tmp="$(mktemp -d "${TMPDIR:-/tmp}/anime-jp-node.XXXXXX")"
    trap 'rm -rf "$tmp"' 0
    curl -fsSL "$base/$filename" -o "$tmp/$filename" || die "could not download Node.js"
    actual="$(sha256sum "$tmp/$filename" | awk '{print $1}')"
    [ "$expected" = "$actual" ] || die "Node.js download checksum mismatch"
    version="${filename#node-}"
    version="${version%-linux-*}"
    dest="$HOME/.local/opt/node-v$version"
    mkdir -p "$dest" "$LOCAL_BIN"
    tar -xzf "$tmp/$filename" -C "$dest" --strip-components=1
    for bin in node npm npx corepack; do
        if [ -e "$dest/bin/$bin" ]; then
            ln -sf "$dest/bin/$bin" "$LOCAL_BIN/$bin"
        fi
    done
    ln -sfn "$dest" "$HOME/.local/opt/node"
    rm -rf "$tmp"
    hash -r 2>/dev/null || true
    command -v node >/dev/null 2>&1 || die "Node.js installation failed"
    command -v npm >/dev/null 2>&1 || die "npm is not available after installing Node.js"
    major="$(node_major)"
    [ "$major" -ge 22 ] 2>/dev/null || die "Node.js >= 22 is required (found $(node --version))"
}

ensure_webtorrent() {
    if command -v webtorrent >/dev/null 2>&1 && webtorrent --version >/dev/null 2>&1; then
        return
    fi
    npm_prefix="${NPM_CONFIG_PREFIX:-$HOME/.local}"
    log "Installing webtorrent-cli with npm (user prefix $npm_prefix)..."
    # --ignore-scripts avoids a broken transitive preinstall hook (ip-set's
    # only-allow pnpm check); rebuild the one native module that is actually needed.
    npm install -g --prefix "$npm_prefix" --ignore-scripts webtorrent-cli@6.0.1
    npm rebuild --prefix "$npm_prefix/lib/node_modules/webtorrent-cli" node-datachannel \
        || die "could not build webtorrent's node-datachannel module"
    case ":$PATH:" in
        *":$npm_prefix/bin:"*) ;;
        *) PATH="$npm_prefix/bin:$PATH"; export PATH ;;
    esac
    hash -r 2>/dev/null || true
    command -v webtorrent >/dev/null 2>&1 || die "webtorrent was installed but $npm_prefix/bin is not on PATH"
    webtorrent --version >/dev/null 2>&1 || die "webtorrent failed to start"
}

ensure_uv() {
    if ! command -v uv >/dev/null 2>&1; then
        log "Installing uv (Python tool runner)..."
        curl -LsSf https://astral.sh/uv/install.sh | sh || die "uv installation failed"
        export PATH="$LOCAL_BIN:$PATH"
        hash -r 2>/dev/null || true
    fi
    command -v uv >/dev/null 2>&1 || die "uv was installed but is not on PATH (expected $LOCAL_BIN/uv)"
    uv python install "$UV_PYTHON" || die "could not install Python $UV_PYTHON with uv"
}

install_python_tools() {
    log "Installing anime-jp, jimaku-dl and ffsubsync with uv..."
    uv tool install --force --python "$UV_PYTHON" "$REPO_URL"
    uv tool install --force --python "$UV_PYTHON" jimaku-dl
    uv tool install --force --python "$UV_PYTHON" ffsubsync
    uv tool update-shell >/dev/null 2>&1 || true
    tool_bin="$(uv tool dir --bin 2>/dev/null || true)"
    if [ -n "$tool_bin" ]; then
        PATH="$tool_bin:$PATH"
        export PATH
    fi
    export PATH="$LOCAL_BIN:$PATH"
    hash -r 2>/dev/null || true
}

verify() {
    log "Verifying installation..."
    missing=""
    for tool in anime-jp fzf mpv webtorrent jimaku-dl; do
        command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
    done
    if [ -n "$missing" ]; then
        die "these required commands are still missing after installation:$missing. Open a new terminal and check your PATH."
    fi
    for tool in ffprobe ffsubsync; do
        command -v "$tool" >/dev/null 2>&1 || warn "$tool was not found on PATH (optional, but recommended)"
    done
    anime-jp help >/dev/null || die "'anime-jp help' failed"
    printf '\n'
    printf '%s\n' "Installed anime-jp and its prerequisites:"
    printf '  %s\n' "anime-jp:   $(command -v anime-jp)"
    printf '  %s\n' "fzf:        $(command -v fzf)"
    printf '  %s\n' "mpv:        $(command -v mpv)"
    printf '  %s\n' "webtorrent: $(command -v webtorrent) ($(webtorrent --version 2>/dev/null | head -n 1))"
    printf '  %s\n' "jimaku-dl:  $(command -v jimaku-dl)"
    printf '  %s\n' "Node.js:    $(node --version)"
    printf '\n'
    printf '%s\n' "Next: get a Jimaku token at https://jimaku.cc -> Settings -> API, then set:"
    printf '%s\n' "  export JIMAKU_API_TOKEN=\"your-token-here\""
    printf '%s\n' "(see the README for fish, PowerShell and cmd.exe.) Open a new terminal if 'anime-jp' is not found."
}

install_system_packages
ensure_node
ensure_webtorrent
ensure_uv
install_python_tools
verify

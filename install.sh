#!/usr/bin/env bash
# Universal Linux installer for ccdesk (Ubuntu, Debian, Fedora, Arch, Omarchy, ...).
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/asloth/ccdesk/master/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/asloth/ccdesk/master/install.sh | bash -s -- --dry-run
#   curl -fsSL https://raw.githubusercontent.com/asloth/ccdesk/master/install.sh | bash -s -- --headless
set -euo pipefail

REPO_URL="https://github.com/asloth/ccdesk.git"
DRY_RUN=0
SKIP_DEPS=0
HEADLESS=0
FROM_GIT=0
VERSION=""

usage() {
  cat <<'EOF'
ccdesk Linux installer

Options:
  --dry-run          Print commands without executing them
  --skip-deps        Skip installing system desktop helper packages
  --headless         Also install Xvfb + window manager for `ccdesk --headless`
  --from-git         Install directly from GitHub master instead of PyPI
  --version X.Y.Z    Install a specific version from PyPI (or tag vX.Y.Z with --from-git)
  -h, --help         Show this help
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --skip-deps) SKIP_DEPS=1 ;;
    --headless) HEADLESS=1 ;;
    --from-git) FROM_GIT=1 ;;
    --version)
      shift
      [ $# -gt 0 ] || { echo "error: --version requires a value" >&2; exit 2; }
      VERSION="$1"
      ;;
    -h|--help) usage; exit 0 ;;
    *) echo "error: unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

info() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mwarning:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }

run() {
  if [ "$DRY_RUN" -eq 1 ]; then
    printf '[dry-run] %s\n' "$*"
  else
    "$@"
  fi
}

[ "$(uname -s)" = "Linux" ] || die "ccdesk currently supports Linux only (detected: $(uname -s))"

# -- 1. Detect distro / package manager --------------------------------------

PKG_MGR=""
DISTRO_LABEL="Linux"
if [ -r /etc/os-release ]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  DISTRO_LABEL="${PRETTY_NAME:-${NAME:-Linux}}"
fi

if command -v pacman >/dev/null 2>&1; then
  PKG_MGR="pacman"
  if command -v omarchy >/dev/null 2>&1 || [ -d /etc/omarchy ]; then
    DISTRO_LABEL="Omarchy (Arch Linux)"
  fi
elif command -v apt-get >/dev/null 2>&1; then
  PKG_MGR="apt"
elif command -v dnf >/dev/null 2>&1; then
  PKG_MGR="dnf"
elif command -v zypper >/dev/null 2>&1; then
  PKG_MGR="zypper"
fi

# -- 2. Detect desktop session -----------------------------------------------

SESSION="x11"
desktop_lower=$(printf '%s' "${XDG_CURRENT_DESKTOP:-}" | tr '[:upper:]' '[:lower:]')
if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] || [[ "$desktop_lower" == *hyprland* ]]; then
  SESSION="wlroots"
elif [ -n "${SWAYSOCK:-}" ] || [[ "$desktop_lower" == *sway* ]]; then
  SESSION="wlroots"
elif [ -n "${WAYLAND_DISPLAY:-}" ] || [ "${XDG_SESSION_TYPE:-}" = "wayland" ]; then
  if [[ "$desktop_lower" == *kde* ]] || [[ "$desktop_lower" == *plasma* ]]; then
    SESSION="kde"
  elif [[ "$desktop_lower" == *gnome* ]] || [[ "$desktop_lower" == *ubuntu* ]]; then
    SESSION="gnome"
  else
    SESSION="wlroots"
  fi
fi

info "Detected $DISTRO_LABEL (package manager: ${PKG_MGR:-unknown}, session: $SESSION)"

# -- 3. Install system desktop helper tools ----------------------------------

install_system_deps() {
  local sudo_cmd=()
  if [ "$(id -u)" -ne 0 ] && command -v sudo >/dev/null 2>&1; then
    sudo_cmd=(sudo)
  fi

  local pkgs=()
  case "$PKG_MGR:$SESSION" in
    pacman:wlroots) pkgs=(grim wtype wl-clipboard) ;;
    pacman:kde)     pkgs=(spectacle ydotool wl-clipboard imagemagick) ;;
    pacman:gnome)   pkgs=(gnome-screenshot ydotool wl-clipboard xdotool) ;;
    pacman:x11)     pkgs=(xdotool scrot wmctrl xclip xorg-xprop xorg-xwininfo xorg-xrandr) ;;

    apt:wlroots)    pkgs=(grim wtype wl-clipboard) ;;
    apt:kde)        pkgs=(kde-spectacle ydotool wl-clipboard imagemagick) ;;
    apt:gnome)      pkgs=(gnome-screenshot ydotool wl-clipboard xdotool) ;;
    apt:x11)        pkgs=(xdotool scrot wmctrl xclip x11-utils x11-xserver-utils) ;;

    dnf:wlroots)    pkgs=(grim wtype wl-clipboard) ;;
    dnf:kde)        pkgs=(spectacle ydotool wl-clipboard ImageMagick) ;;
    dnf:gnome)      pkgs=(gnome-screenshot ydotool wl-clipboard xdotool) ;;
    dnf:x11)        pkgs=(xdotool scrot wmctrl xclip xprop xwininfo xrandr) ;;

    zypper:wlroots) pkgs=(grim wtype wl-clipboard) ;;
    zypper:kde)     pkgs=(spectacle ydotool wl-clipboard ImageMagick) ;;
    zypper:gnome)   pkgs=(gnome-screenshot ydotool wl-clipboard xdotool) ;;
    zypper:x11)     pkgs=(xdotool scrot wmctrl xclip xprop xwininfo xrandr) ;;
  esac

  if [ "$HEADLESS" -eq 1 ]; then
    case "$PKG_MGR" in
      pacman) pkgs+=(xorg-server-xvfb bspwm) ;;
      apt)    pkgs+=(xvfb bspwm) ;;
      dnf)    pkgs+=(xorg-x11-server-Xvfb openbox) ;;
      zypper) pkgs+=(xorg-x11-server-extra openbox) ;;
    esac
  fi

  # Ensure python3-venv exists on Debian/Ubuntu if neither uv nor pipx is installed
  if [ "$PKG_MGR" = "apt" ] && ! command -v uv >/dev/null 2>&1 && ! command -v pipx >/dev/null 2>&1; then
    pkgs+=(python3-venv python3-pip)
  fi

  if [ ${#pkgs[@]} -eq 0 ]; then
    warn "unknown package manager; install desktop tools manually (see README.md)"
    return 0
  fi

  info "Installing desktop helper packages: ${pkgs[*]}"
  case "$PKG_MGR" in
    pacman) run "${sudo_cmd[@]}" pacman -S --needed --noconfirm "${pkgs[@]}" ;;
    apt)
      run "${sudo_cmd[@]}" apt-get update
      run "${sudo_cmd[@]}" apt-get install -y "${pkgs[@]}"
      ;;
    dnf)    run "${sudo_cmd[@]}" dnf install -y "${pkgs[@]}" ;;
    zypper) run "${sudo_cmd[@]}" zypper --non-interactive install "${pkgs[@]}" ;;
  esac

  if [ "$SESSION" = "kde" ] && ! command -v kdotool >/dev/null 2>&1; then
    warn "KDE Plasma window control also needs kdotool >= 0.3 (AUR: yay -S kdotool, or: cargo install kdotool)"
  elif [ "$SESSION" = "gnome" ]; then
    warn "GNOME Wayland limits native window/pointer control (input needs ydotoold; full support works via --headless or an Xorg session)"
  fi
}

if [ "$SKIP_DEPS" -eq 0 ]; then
  install_system_deps
else
  info "Skipping system helper packages (--skip-deps)"
fi

# -- 4. Install ccdesk Python package ----------------------------------------

package_spec() {
  if [ "$FROM_GIT" -eq 1 ]; then
    if [ -n "$VERSION" ]; then
      printf 'git+%s@v%s' "$REPO_URL" "${VERSION#v}"
    else
      printf 'git+%s' "$REPO_URL"
    fi
  else
    if [ -n "$VERSION" ]; then
      printf 'ccdesk==%s' "${VERSION#v}"
    else
      printf 'ccdesk'
    fi
  fi
}

SPEC=$(package_spec)
GIT_FALLBACK="git+${REPO_URL}"
[ -n "$VERSION" ] && GIT_FALLBACK="git+${REPO_URL}@v${VERSION#v}"

# Explicit `|| return 1` is required on every command because bash disables
# `set -e` inside functions invoked as part of an `if ! ...` condition.
install_with_uv() {
  info "Installing ccdesk via uv tool ($1)"
  run uv tool install --upgrade "$1" || return 1
}

install_with_pipx() {
  info "Installing ccdesk via pipx ($1)"
  run pipx install --force "$1" || return 1
}

install_with_venv() {
  local venv_dir="${XDG_DATA_HOME:-$HOME/.local/share}/ccdesk/venv"
  local bin_dir="$HOME/.local/bin"
  command -v python3 >/dev/null 2>&1 || { warn "python3 (>= 3.10) is required"; return 1; }
  info "Installing ccdesk into isolated venv ($venv_dir)"
  if [ ! -d "$venv_dir" ]; then
    run python3 -m venv "$venv_dir" || return 1
  fi
  run "$venv_dir/bin/pip" install --upgrade pip || return 1
  run "$venv_dir/bin/pip" install --upgrade "$1" || return 1
  run mkdir -p "$bin_dir" || return 1
  run ln -sf "$venv_dir/bin/ccdesk" "$bin_dir/ccdesk" || return 1
}

install_ccdesk() {
  local target="$1"
  if command -v uv >/dev/null 2>&1; then
    install_with_uv "$target" || return 1
  elif command -v pipx >/dev/null 2>&1; then
    install_with_pipx "$target" || return 1
  else
    install_with_venv "$target" || return 1
  fi
}

if ! install_ccdesk "$SPEC"; then
  if [ "$FROM_GIT" -eq 0 ]; then
    warn "PyPI install failed; falling back to GitHub ($GIT_FALLBACK)"
    install_ccdesk "$GIT_FALLBACK"
  else
    die "failed to install ccdesk"
  fi
fi

# -- 5. Post-install check ---------------------------------------------------

case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *)
    warn "$HOME/.local/bin is not in your PATH. Add this to your shell profile:"
    printf '  export PATH="$HOME/.local/bin:$PATH"\n'
    ;;
esac

info "Done! Next steps:"
printf '  ccdesk doctor        # check display, helper tools, and accessibility bus\n'
printf '  ccdesk install       # connect Claude Code and install the computer-use skill\n'
printf '  ccdesk upgrade       # update ccdesk later\n'

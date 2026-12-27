#!/bin/sh
# Installs V++ on Linux and Mac:  curl -fsSL https://master3716.github.io/VPP/install.sh | sh
#
# It downloads one program into ~/.vpp and puts ~/.vpp/bin on your PATH. No admin rights are needed.
# Run it again to update. To remove V++, delete ~/.vpp.
#
#   VPP_VERSION=0.2.0   install this version instead of the newest one
#   VPP_HOME=/some/dir  install somewhere else
#   VPP_NO_PATH=1       leave your shell's settings alone
set -eu

main() {
  repo=https://github.com/master3716/VPP
  home=${VPP_HOME:-${HOME:?}/.vpp}

  case $(uname -s) in
    Linux) system=linux ;;
    Darwin) system=macos ;;
    *) stop "this script is for Linux and Mac. On Windows, use PowerShell: irm https://master3716.github.io/VPP/install.ps1 | iex" ;;
  esac
  case $(uname -m) in
    x86_64 | amd64) chip=x64 ;;
    arm64 | aarch64) chip=arm64 ;;
    *) stop "there is no ready-made V++ for $(uname -m) yet" ;;
  esac
  # A Mac with an Apple chip can pretend to be an Intel one.
  if [ "$system" = macos ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" = 1 ]; then chip=arm64; fi
  if [ "$system" = linux ] && [ -z "$(getconf GNU_LIBC_VERSION 2>/dev/null || true)" ]; then
    stop "this Linux does not use glibc (Alpine, for example). Install with Python instead: pip install git+$repo"
  fi

  name=vpp-$system-$chip.tar.gz
  if [ -n "${VPP_VERSION:-}" ]; then from=$repo/releases/download/v${VPP_VERSION#v}; else from=$repo/releases/latest/download; fi

  tmp=$(mktemp -d)
  trap 'rm -rf "${tmp:?}"' EXIT
  echo "Downloading V++ for $system $chip..."
  if ! get "$from/$name" "$tmp/$name" || ! get "$from/$name.sha256" "$tmp/sum"; then
    stop "could not download $from/$name
If your internet works, this version may still be building. Look at $repo/releases and try again in a few minutes"
  fi

  want=$(cat "$tmp/sum")
  if command -v sha256sum >/dev/null 2>&1; then have=$(sha256sum "$tmp/$name"); else have=$(shasum -a 256 "$tmp/$name"); fi
  if [ -z "$want" ] || [ "$want" != "${have%% *}" ]; then stop "the download is damaged. Please try again"; fi

  mkdir "$tmp/new"
  tar -xzf "$tmp/$name" -C "$tmp/new"
  "$tmp/new/bin/vpp" --version >/dev/null || stop "the program does not start on this computer"
  # Only a folder that holds an earlier V++ is ever replaced.
  if [ -e "$home/bin" ] && [ ! -d "$home/bin/_internal/vpp" ]; then stop "$home/bin holds something else. Set VPP_HOME to another folder"; fi
  mkdir -p "$home"
  rm -rf "${home:?}/bin"
  mv "$tmp/new/bin" "$home/bin"
  echo "Installed $("$home/bin/vpp" --version) in $home/bin"

  on_path=yes
  case ":$PATH:" in *":$home/bin:"*) ;; *) on_path=no; [ -n "${VPP_NO_PATH:-}" ] || add_path ;; esac

  if [ "$on_path" = yes ]; then
    found=$(command -v vpp || true)
    [ "$found" = "$home/bin/vpp" ] || echo "Note: another vpp comes first on your PATH: $found"
  fi
  missing=
  command -v npm >/dev/null 2>&1 || missing="$missing
  Node.js 22 or newer, for web pages: https://nodejs.org"
  command -v cargo >/dev/null 2>&1 || missing="$missing
  Rust, for servers and terminal apps: https://rustup.rs"
  if [ -n "$missing" ]; then printf '\nV++ also uses these to build apps. You do not have them yet:%s\n' "$missing"; fi

  echo
  if [ "$on_path" = no ]; then echo "Open a new terminal, then start a project:"; else echo "Start a project:"; fi
  printf '\n  vpp init my-app\n  cd my-app\n  vpp run\n'
}

add_path() {
  line="export PATH=\"$home/bin:\$PATH\""
  case $(basename "${SHELL:-sh}") in
    zsh) file=${ZDOTDIR:-$HOME}/.zshrc ;;
    bash) if [ "$system" = macos ]; then file=$HOME/.bash_profile; else file=$HOME/.bashrc; fi ;;
    fish)
      file=${XDG_CONFIG_HOME:-$HOME/.config}/fish/conf.d/vpp.fish
      line="set -gx PATH \"$home/bin\" \$PATH" ;;
    *) file=$HOME/.profile ;;
  esac
  mkdir -p "$(dirname "$file")"
  if ! grep -qsF "$line" "$file"; then printf '\n# V++\n%s\n' "$line" >>"$file"; fi
  echo "Added it to your PATH in $file"
}

get() {
  if command -v curl >/dev/null 2>&1; then curl -fsSL --retry 3 -o "$2" "$1"
  elif command -v wget >/dev/null 2>&1; then wget -qO "$2" "$1"
  else stop "curl or wget is needed"; fi
}

stop() {
  echo "error: $1" >&2
  exit 1
}

main

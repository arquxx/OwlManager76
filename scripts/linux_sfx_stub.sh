#!/usr/bin/env bash
set -euo pipefail

# OwlManager76 Self-Extracting Linux / Steam Deck Installer
APP_VERSION_NAME="__APP_VERSION_NAME__"
PAYLOAD_SHA256="__PAYLOAD_SHA256__"
PAYLOAD_BYTES="__PAYLOAD_BYTES__"

SELF="$(readlink -f "$0" 2>/dev/null || printf '%s' "$0")"
DEFAULT_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/OwlManager76"
INSTALL_DIR="$DEFAULT_DIR"
EXTRACT_ONLY=0
NO_DESKTOP=0
NO_LAUNCH=0
VERIFY_ONLY=0
UNINSTALL=0
CUSTOM_DIR=0

has_gui_session() {
    [[ ! -t 1 && ( -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ) ]]
}

gui_info() {
    local msg="$1"
    echo "[OwlManager76] $msg"
    if has_gui_session; then
        if command -v kdialog >/dev/null 2>&1; then
            kdialog --title "OwlManager76 Setup v$APP_VERSION_NAME" --msgbox "$msg" >/dev/null 2>&1 || true
        elif command -v zenity >/dev/null 2>&1; then
            zenity --info --title="OwlManager76 Setup v$APP_VERSION_NAME" --text="$msg" >/dev/null 2>&1 || true
        fi
    fi
}

gui_error() {
    local msg="$1"
    echo "[OwlManager76] ERROR: $msg" >&2
    if has_gui_session; then
        if command -v kdialog >/dev/null 2>&1; then
            kdialog --title "OwlManager76 Setup — Error" --error "$msg" >/dev/null 2>&1 || true
        elif command -v zenity >/dev/null 2>&1; then
            zenity --error --title="OwlManager76 Setup — Error" --text="$msg" >/dev/null 2>&1 || true
        fi
    fi
}

usage() {
    cat <<EOF
OwlManager76 v$APP_VERSION_NAME — Linux / Steam Deck One-Click Installer

Usage: bash $(basename "$0") [options]

Options:
  --dir <path>      Install directory (default: $DEFAULT_DIR)
  --extract-only    Unpack files only (skip desktop shortcut and launch)
  --no-desktop      Skip Application Menu and Desktop shortcuts
  --no-launch       Do not launch OwlManager76 after installing
  --verify          Verify embedded SHA-256 payload checksum and exit
  --uninstall       Remove installed app and shortcuts (keeps user configs/backups)
  --help, -h        Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dir)
            [[ $# -lt 2 ]] && { echo "Missing value for --dir" >&2; exit 2; }
            INSTALL_DIR="$2"
            CUSTOM_DIR=1
            shift 2
            ;;
        --dir=*)
            INSTALL_DIR="${1#--dir=}"
            CUSTOM_DIR=1
            shift
            ;;
        --extract-only) EXTRACT_ONLY=1; shift ;;
        --no-desktop) NO_DESKTOP=1; shift ;;
        --no-launch) NO_LAUNCH=1; shift ;;
        --verify) VERIFY_ONLY=1; shift ;;
        --uninstall) UNINSTALL=1; shift ;;
        --help|-h) usage; exit 0 ;;
        *)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

get_archive_line() {
    local line
    line="$(awk '/^__OWLMANAGER76_ARCHIVE__$/ {print NR + 1; exit 0;}' "$SELF")"
    if [[ -z "$line" ]]; then
        gui_error "Archive marker not found inside installer."
        exit 1
    fi
    printf '%s' "$line"
}

stream_payload() {
    local start_line
    start_line="$(get_archive_line)"
    tail -n +"$start_line" "$SELF"
}

verify_payload() {
    local actual
    if ! command -v sha256sum >/dev/null 2>&1; then
        gui_error "sha256sum is required to verify the installer payload."
        exit 1
    fi
    actual="$(stream_payload | sha256sum | awk '{print $1}')"
    if [[ "$actual" != "$PAYLOAD_SHA256" ]]; then
        gui_error "Checksum verification FAILED!
Expected: $PAYLOAD_SHA256
Actual:   $actual

Do not run this file. Re-download from https://f76.online/."
        return 1
    fi
    echo "[OwlManager76] Payload SHA-256 verified OK ($actual, $PAYLOAD_BYTES bytes)."
    return 0
}

do_uninstall() {
    local data_home="${XDG_DATA_HOME:-$HOME/.local/share}"
    if [[ -x "$INSTALL_DIR/launch_linux.sh" ]]; then
        "$INSTALL_DIR/launch_linux.sh" --uninstall-desktop >/dev/null 2>&1 || true
    else
        rm -f "$data_home/applications/owlmanager76.desktop"
        rm -f "$data_home/icons/hicolor/256x256/apps/owlmanager76.png"
        rm -f "$HOME/Desktop/OwlManager76.desktop"
    fi
    if [[ -d "$INSTALL_DIR" ]]; then
        case "$INSTALL_DIR" in
            "/"|"$HOME"|"$data_home"|"/usr"|"/var"|"/etc")
                gui_error "Refusing to remove unsafe directory: $INSTALL_DIR"
                exit 1
                ;;
        esac
        rm -rf "$INSTALL_DIR"
    fi
    gui_info "OwlManager76 removed from $INSTALL_DIR. Your config and backups in ~/.config/owlmanager76 were preserved."
}

if [[ "$VERIFY_ONLY" -eq 1 ]]; then
    verify_payload
    exit $?
fi

if [[ "$UNINSTALL" -eq 1 ]]; then
    do_uninstall
    exit 0
fi

# Interactive GUI prompt on double-click (Steam Deck / KDE / GNOME)
if has_gui_session && [[ "$EXTRACT_ONLY" -eq 0 && "$CUSTOM_DIR" -eq 0 ]]; then
    if command -v kdialog >/dev/null 2>&1; then
        if ! kdialog --title "OwlManager76 Setup v$APP_VERSION_NAME" \
            --yesno "Install OwlManager76 v$APP_VERSION_NAME into:\n$INSTALL_DIR\n\nNo root/sudo is required. Existing settings and .venv are preserved." \
            --yes-label "Install & Launch" --no-label "Cancel"; then
            exit 0
        fi
        if chosen="$(kdialog --title "Choose Install Folder (Optional)" --getexistingdirectory "$INSTALL_DIR" 2>/dev/null || true)"; then
            if [[ -n "$chosen" ]]; then
                INSTALL_DIR="$chosen"
            fi
        fi
    elif command -v zenity >/dev/null 2>&1; then
        if ! zenity --question --title="OwlManager76 Setup v$APP_VERSION_NAME" \
            --text="Install OwlManager76 v$APP_VERSION_NAME into:\n$INSTALL_DIR\n\nNo root/sudo is required. Existing settings and .venv are preserved." \
            --ok-label="Install & Launch" --cancel-label="Cancel"; then
            exit 0
        fi
    fi
fi

if ! command -v tar >/dev/null 2>&1; then
    gui_error "tar is required to unpack OwlManager76."
    exit 1
fi

echo "[OwlManager76] Verifying installer integrity..."
verify_payload || exit 1

TMP_STAGE="$(mktemp -d)"
cleanup() {
    rm -rf "${TMP_STAGE:-}"
}
trap cleanup EXIT

echo "[OwlManager76] Unpacking v$APP_VERSION_NAME..."
stream_payload | tar -xzmf - -C "$TMP_STAGE"

# Find top-level folder inside extracted archive
SRC_ROOT="$(find "$TMP_STAGE" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
if [[ -z "$SRC_ROOT" || ! -f "$SRC_ROOT/launch_linux.sh" ]]; then
    gui_error "Extracted archive is missing launch_linux.sh."
    exit 1
fi

mkdir -p "$INSTALL_DIR"

# Preserve existing .venv and user data on upgrade by copying extracted files over
if command -v cp >/dev/null 2>&1; then
    cp -a "$SRC_ROOT"/. "$INSTALL_DIR"/
fi
chmod 755 "$INSTALL_DIR/launch_linux.sh"
if [[ -f "$INSTALL_DIR/OwlManager76.desktop" ]]; then
    chmod 755 "$INSTALL_DIR/OwlManager76.desktop"
fi

echo "[OwlManager76] Installed files to: $INSTALL_DIR"

if [[ "$EXTRACT_ONLY" -eq 1 ]]; then
    exit 0
fi

if [[ "$NO_DESKTOP" -eq 0 ]]; then
    "$INSTALL_DIR/launch_linux.sh" --install-desktop || true
fi

if [[ "$NO_LAUNCH" -eq 1 ]]; then
    gui_info "OwlManager76 v$APP_VERSION_NAME installed to $INSTALL_DIR.
Launch anytime from your Application Menu or $INSTALL_DIR/launch_linux.sh"
    exit 0
fi

echo "[OwlManager76] Launching OwlManager76..."
exec "$INSTALL_DIR/launch_linux.sh"
exit 0
__OWLMANAGER76_ARCHIVE__

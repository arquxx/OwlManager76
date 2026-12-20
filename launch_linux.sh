#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

# GUI feedback helpers for non-TTY desktop launches (Steam Deck / KDE / GNOME)
has_gui_session() {
    [[ ! -t 1 && ( -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ) ]]
}

ui_info() {
    local msg="$1"
    echo "[OwlManager76] $msg"
    if has_gui_session; then
        if command -v kdialog >/dev/null 2>&1; then
            kdialog --title "OwlManager76" --msgbox "$msg" >/dev/null 2>&1 || true
        elif command -v zenity >/dev/null 2>&1; then
            zenity --info --title="OwlManager76" --text="$msg" >/dev/null 2>&1 || true
        fi
    fi
}

ui_error() {
    local msg="$1"
    echo "[OwlManager76] $msg" >&2
    if has_gui_session; then
        if command -v kdialog >/dev/null 2>&1; then
            kdialog --title "OwlManager76 — Error" --error "$msg" >/dev/null 2>&1 || true
        elif command -v zenity >/dev/null 2>&1; then
            zenity --error --title="OwlManager76 — Error" --text="$msg" >/dev/null 2>&1 || true
        fi
    fi
}

is_immutable_host() {
    [[ -f /run/ostree-booted ]]
}

is_steamos() {
    [[ -f /etc/os-release ]] && grep -qiE '^(ID|ID_LIKE)=.*steamos' /etc/os-release
}

# Pick a wheel-compatible Python interpreter (prefer 3.11-3.13 and /usr/bin/python3
# over bleeding-edge Homebrew/3.14+ builds that may lack prebuilt PyQt6 wheels).
choose_python() {
    local cand ver maj min
    local -a candidates=()
    if [[ -n "${OWLMANAGER_PYTHON:-}" ]]; then
        candidates+=("$OWLMANAGER_PYTHON")
    fi
    for p in python3.13 python3.12 python3.11 /usr/bin/python3.13 /usr/bin/python3.12 /usr/bin/python3.11 /usr/bin/python3 python3; do
        if command -v "$p" >/dev/null 2>&1; then
            candidates+=("$(command -v "$p")")
        fi
    done

    # First pass: prefer Python 3.11 - 3.13 (guaranteed PyQt6 binary wheels)
    for cand in "${candidates[@]}"; do
        ver="$("$cand" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true)"
        maj="${ver%%.*}"
        min="${ver#*.}"
        if [[ "$maj" == "3" && "$min" =~ ^[0-9]+$ && "$min" -ge 11 && "$min" -le 13 ]]; then
            echo "$cand"
            return 0
        fi
    done
    # Second pass: prefer any candidate that already has PyQt6 and PIL installed
    for cand in "${candidates[@]}"; do
        ver="$("$cand" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true)"
        maj="${ver%%.*}"
        min="${ver#*.}"
        if [[ "$maj" == "3" && "$min" =~ ^[0-9]+$ && "$min" -ge 11 ]]; then
            if "$cand" -c "import PyQt6, PIL" >/dev/null 2>&1; then
                echo "$cand"
                return 0
            fi
        fi
    done
    # Third pass: any Python >= 3.11 (system /usr/bin/python3 before Homebrew)
    for cand in "${candidates[@]}"; do
        ver="$("$cand" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true)"
        maj="${ver%%.*}"
        min="${ver#*.}"
        if [[ "$maj" == "3" && "$min" =~ ^[0-9]+$ && "$min" -ge 11 ]]; then
            echo "$cand"
            return 0
        fi
    done
    return 1
}

distro_help_text() {
    if is_steamos; then
        cat <<'EOF'
SteamOS detected (read-only root): do NOT use sudo pacman.
Options:
  1) Install uv in user space (https://docs.astral.sh/uv/) and re-run ./launch_linux.sh
  2) Or set OWLMANAGER_PYTHON=/usr/bin/python3.12 (if available)
  3) Or run inside Distrobox: distrobox create -i fedora:41 -n owl76
EOF
    elif is_immutable_host; then
        cat <<'EOF'
Immutable ostree host detected (Bazzite / Kinoite / Silverblue): do NOT layer packages with sudo dnf.
Options:
  1) Install uv in user space and re-run ./launch_linux.sh (auto-selects Python 3.12)
  2) Or set OWLMANAGER_PYTHON=/usr/bin/python3.12
  3) Or run inside Distrobox: distrobox create -i fedora:41 -n owl76
EOF
    else
        cat <<'EOF'
Install Python 3.11+ with PyQt6 and Pillow:
  Arch / CachyOS: sudo pacman -S --needed python python-pyqt6 python-pillow p7zip
  Ubuntu / Debian: sudo apt install -y python3 python3-venv python3-pyqt6 python3-pil p7zip-full
  Fedora / Nobara: sudo dnf install -y python3 python3-pyqt6 python3-pillow p7zip-plugins
EOF
    fi
}

install_desktop_entry() {
    local no_desktop_icon=0
    shift || true
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --no-desktop-icon) no_desktop_icon=1 ;;
        esac
        shift
    done

    local data_home="${XDG_DATA_HOME:-$HOME/.local/share}"
    local apps_dir="$data_home/applications"
    local icon_dir="$data_home/icons/hicolor/256x256/apps"
    local icon_dest="$icon_dir/owlmanager76.png"
    local icon_val="applications-games"

    mkdir -p "$apps_dir" "$icon_dir"
    if [[ -f "$DIR/assets/owlmanager76.png" ]]; then
        cp -f "$DIR/assets/owlmanager76.png" "$icon_dest"
        chmod 644 "$icon_dest"
        icon_val="owlmanager76"
    fi

    local entry_file="$apps_dir/owlmanager76.desktop"
    cat > "$entry_file" <<EOF
[Desktop Entry]
Type=Application
Name=OwlManager76
GenericName=Fallout 76 Mod Manager
Comment=Fallout 76 Mod Manager, INI Studio & Proton/Vulkan Suite
Exec="$DIR/launch_linux.sh"
Path=$DIR
Icon=$icon_val
Terminal=false
StartupWMClass=OwlManager76
Categories=Game;Utility;
EOF
    chmod 644 "$entry_file"

    if [[ "$no_desktop_icon" -eq 0 && -d "$HOME/Desktop" ]]; then
        local desk_file="$HOME/Desktop/OwlManager76.desktop"
        cp -f "$entry_file" "$desk_file"
        chmod 755 "$desk_file"
        if command -v gio >/dev/null 2>&1; then
            gio set "$desk_file" metadata::trusted true >/dev/null 2>&1 || true
        fi
        echo "[OwlManager76] Desktop shortcut created: $desk_file"
    fi

    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$apps_dir" >/dev/null 2>&1 || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -f -t "$data_home/icons/hicolor" >/dev/null 2>&1 || true
    fi
    echo "[OwlManager76] Application menu entry installed: $entry_file"
}

uninstall_desktop_entry() {
    local data_home="${XDG_DATA_HOME:-$HOME/.local/share}"
    rm -f "$data_home/applications/owlmanager76.desktop"
    rm -f "$data_home/icons/hicolor/256x256/apps/owlmanager76.png"
    rm -f "$HOME/Desktop/OwlManager76.desktop"
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$data_home/applications" >/dev/null 2>&1 || true
    fi
    echo "[OwlManager76] Desktop entries and icon removed."
}

run_doctor() {
    echo "=== OwlManager76 Linux Environment Doctor ==="
    echo "Install dir: $DIR"
    if [[ -f /etc/os-release ]]; then
        grep -E '^(NAME|PRETTY_NAME|ID|ID_LIKE|VERSION_ID)=' /etc/os-release || true
    fi
    if is_steamos; then
        echo "SteamOS: yes"
    else
        echo "SteamOS: no"
    fi
    if is_immutable_host; then
        echo "Immutable (ostree): yes"
    else
        echo "Immutable (ostree): no"
    fi
    if [[ -x "$DIR/OwlManager76" ]]; then
        echo "Bundled binary: $DIR/OwlManager76"
    else
        echo "Bundled binary: none (source + .venv mode)"
    fi
    echo "Python candidates:"
    local p found=0
    for p in "${OWLMANAGER_PYTHON:-}" python3.13 python3.12 python3.11 /usr/bin/python3.13 /usr/bin/python3.12 /usr/bin/python3.11 /usr/bin/python3 python3; do
        [[ -z "$p" ]] && continue
        if command -v "$p" >/dev/null 2>&1; then
            local bin ver qt_ok pil_ok
            bin="$(command -v "$p")"
            ver="$("$bin" -c 'import sys; print(sys.version.split()[0])' 2>/dev/null || echo unknown)"
            qt_ok="$("$bin" -c 'import PyQt6; print("yes")' 2>/dev/null || echo no)"
            pil_ok="$("$bin" -c 'import PIL; print("yes")' 2>/dev/null || echo no)"
            echo "  - $bin (Python $ver, PyQt6=$qt_ok, Pillow=$pil_ok)"
            found=1
        fi
    done
    [[ "$found" -eq 0 ]] && echo "  - (none found)"
    local sel_py
    sel_py="$(choose_python || true)"
    echo "Selected Python: ${sel_py:-NONE}"
    if command -v uv >/dev/null 2>&1; then
        echo "uv: $(command -v uv)"
    else
        echo "uv: not installed"
    fi
    if command -v 7z >/dev/null 2>&1; then
        echo "7z: $(command -v 7z)"
    else
        echo "7z: not installed (.7z/.rar extraction disabled; .zip/.ba2 still work)"
    fi
    echo "Steam library discovery:"
    local vdf
    for vdf in \
        "$HOME/.local/share/Steam/steamapps/libraryfolders.vdf" \
        "$HOME/.steam/steam/steamapps/libraryfolders.vdf" \
        "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/libraryfolders.vdf"; do
        if [[ -f "$vdf" ]]; then
            echo "  - Found VDF: $vdf"
            grep '"path"' "$vdf" 2>/dev/null | sed 's/^[[:space:]]*/      /' || true
        fi
    done
    echo "Existing .venv: $([[ -x "$DIR/.venv/bin/python" ]] && echo yes || echo no)"
}

# Handle utility CLI flags before launching
case "${1:-}" in
    --install-desktop)
        install_desktop_entry "$@"
        exit 0
        ;;
    --uninstall-desktop)
        uninstall_desktop_entry
        exit 0
        ;;
    --doctor)
        run_doctor
        exit 0
        ;;
esac

# Run bundled standalone binary if present
if [[ -x "$DIR/OwlManager76" ]]; then
    exec "$DIR/OwlManager76" "$@"
fi

PY_BIN="$(choose_python || true)"
if [[ -z "$PY_BIN" ]]; then
    ui_error "Python 3.11+ not found.

$(distro_help_text)"
    exit 1
fi

VENV="$DIR/.venv"

# Reuse existing .venv when healthy
if [[ -x "$VENV/bin/python" ]] && "$VENV/bin/python" -c "import PyQt6, PIL" >/dev/null 2>&1; then
    exec "$VENV/bin/python" "$DIR/main.py" "$@"
fi

# System-Qt fast path: if selected Python already provides PyQt6 + PIL, avoid downloading wheels
if "$PY_BIN" -c "import PyQt6, PIL" >/dev/null 2>&1; then
    if [[ ! -x "$VENV/bin/python" ]]; then
        if "$PY_BIN" -m venv --system-site-packages "$VENV" >/dev/null 2>&1; then
            exec "$VENV/bin/python" "$DIR/main.py" "$@"
        fi
    fi
    exec "$PY_BIN" "$DIR/main.py" "$@"
fi

# Create .venv if missing
if [[ ! -x "$VENV/bin/python" ]]; then
    echo "[OwlManager76] First-time setup: creating .venv using $PY_BIN..."
    if ! "$PY_BIN" -m venv "$VENV"; then
        if command -v uv >/dev/null 2>&1; then
            echo "[OwlManager76] Falling back to uv venv --python 3.12..."
            if uv venv --python 3.12 "$VENV" && uv pip install --python "$VENV/bin/python" --only-binary=:all: -r "$DIR/requirements.txt"; then
                exec "$VENV/bin/python" "$DIR/main.py" "$@"
            fi
            ui_error "Failed to create Python virtual environment with both venv and uv.

$(distro_help_text)"
            exit 1
        else
            ui_error "Failed to create virtual environment using $PY_BIN.

$(distro_help_text)"
            exit 1
        fi
    fi
fi

# Install dependencies inside .venv (binary wheels first)
if ! "$VENV/bin/python" -c "import PyQt6, PIL" >/dev/null 2>&1; then
    echo "[OwlManager76] Installing PyQt6 and Pillow (binary wheels preferred)..."
    "$VENV/bin/python" -m pip install --upgrade pip >/dev/null 2>&1 || true
    if ! "$VENV/bin/python" -m pip install --only-binary=:all: -r "$DIR/requirements.txt"; then
        if command -v uv >/dev/null 2>&1; then
            echo "[OwlManager76] Retrying via uv with Python 3.12 binary wheels..."
            rm -rf "$VENV"
            if uv venv --python 3.12 "$VENV" && uv pip install --python "$VENV/bin/python" --only-binary=:all: -r "$DIR/requirements.txt"; then
                exec "$VENV/bin/python" "$DIR/main.py" "$@"
            fi
        fi
        if is_immutable_host || is_steamos; then
            ui_error "No prebuilt PyQt6 wheel available for $("$VENV/bin/python" --version 2>&1).
Skipping source build on immutable host.

$(distro_help_text)"
            exit 1
        fi
        if ! "$VENV/bin/python" -m pip install -r "$DIR/requirements.txt"; then
            ui_error "Failed to install PyQt6 / Pillow inside .venv.

$(distro_help_text)"
            exit 1
        fi
    fi
fi

exec "$VENV/bin/python" "$DIR/main.py" "$@"

#!/usr/bin/env bash
set -euo pipefail

# OwlManager76 One-Line Installer for Linux & Steam Deck
# Source: https://f76.online/install.sh (HTTPS + SHA-256 verified)
BASE_URL="${OWLMANAGER_BASE_URL:-https://f76.online}"
MANIFEST_URL="${BASE_URL}/api/update/manifest.json"
DRY_RUN=0
FORWARD_ARGS=()

usage() {
    cat <<'EOF'
OwlManager76 One-Line Installer (Linux & Steam Deck)

Usage: curl -fsSL https://f76.online/install.sh | bash -s -- [options]

Options:
  --dry-run         Print resolved download URL and SHA-256 without installing
  --dir <path>      Custom install directory (default: ~/.local/share/OwlManager76)
  --no-desktop      Skip Application Menu and Desktop shortcuts
  --no-launch       Install without launching immediately
  --uninstall       Uninstall from the target directory
  --help, -h        Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run) DRY_RUN=1; shift ;;
        --help|-h) usage; exit 0 ;;
        --dir)
            [[ $# -lt 2 ]] && { echo "Missing value for --dir" >&2; exit 2; }
            FORWARD_ARGS+=("$1" "$2")
            shift 2
            ;;
        --dir=*|--no-desktop|--no-launch|--extract-only|--uninstall)
            FORWARD_ARGS+=("$1")
            shift
            ;;
        *)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

fetch_text() {
    local url="$1"
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL --proto '=https' --tlsv1.2 "$url"
    elif command -v wget >/dev/null 2>&1; then
        wget -qO- --https-only "$url"
    else
        echo "[OwlManager76] ERROR: curl or wget is required." >&2
        exit 1
    fi
}

download_file() {
    local url="$1"
    local out="$2"
    if command -v curl >/dev/null 2>&1; then
        curl -fSL --proto '=https' --tlsv1.2 -o "$out" "$url"
    elif command -v wget >/dev/null 2>&1; then
        wget --https-only -O "$out" "$url"
    else
        echo "[OwlManager76] ERROR: curl or wget is required." >&2
        exit 1
    fi
}

TMP_DIR="$(mktemp -d)"
cleanup() {
    rm -rf "${TMP_DIR:-}"
}
trap cleanup EXIT

echo "[OwlManager76] Fetching release manifest from $MANIFEST_URL..."
MANIFEST_JSON="$(fetch_text "$MANIFEST_URL")"

# Extract linux_run (preferred) or fallback to linux tar.gz
parse_manifest() {
    local json="$1"
    if command -v python3 >/dev/null 2>&1; then
        python3 - "$json" <<'PY'
import json, sys
data = json.loads(sys.argv[1])
plats = data.get("platforms") or {}
info = plats.get("linux_run") or plats.get("linux") or {}
kind = "run" if plats.get("linux_run") else "tar"
ver = str(data.get("version") or "")
url = str(info.get("url") or "")
sha = str(info.get("sha256") or "").lower()
if not url or not sha:
    raise SystemExit("Manifest missing linux download URL or SHA-256")
print(f"{kind}|{ver}|{url}|{sha}")
PY
    else
        # Portable awk/sed fallback when python3 is absent
        local block url sha ver kind="run"
        block="$(printf '%s' "$json" | tr '\n' ' ' | sed -n 's/.*"linux_run"[[:space:]]*:[[:space:]]*{\([^}]*\)}.*/\1/p')"
        if [[ -z "$block" ]]; then
            kind="tar"
            block="$(printf '%s' "$json" | tr '\n' ' ' | sed -n 's/.*"linux"[[:space:]]*:[[:space:]]*{\([^}]*\)}.*/\1/p')"
        fi
        url="$(printf '%s' "$block" | sed -n 's/.*"url"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')"
        sha="$(printf '%s' "$block" | sed -n 's/.*"sha256"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | tr 'A-F' 'a-f')"
        ver="$(printf '%s' "$json" | tr '\n' ' ' | sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')"
        [[ -z "$url" || -z "$sha" ]] && { echo "Manifest missing linux download URL or SHA-256" >&2; exit 1; }
        printf '%s|%s|%s|%s\n' "$kind" "$ver" "$url" "$sha"
    fi
}

PARSED="$(parse_manifest "$MANIFEST_JSON")"
IFS='|' read -r KIND VERSION REL_URL EXPECTED_SHA <<< "$PARSED"

if [[ "$REL_URL" == http://* || "$REL_URL" == https://* ]]; then
    DL_URL="$REL_URL"
else
    DL_URL="${BASE_URL}${REL_URL}"
fi

if [[ "$DL_URL" != https://* ]]; then
    echo "[OwlManager76] ERROR: Refusing insecure download URL: $DL_URL" >&2
    exit 1
fi

# Version 10.0.0 is called "1.0 Beta", 10.0.1 is "1.01 Beta", 10.1.0 is "1.1.0 Beta". Keep in step with display_version() in the app.
VERSION_NAME="$VERSION"
if [[ "$VERSION" =~ ^10\.([0-9]+)\.([0-9]+)$ ]]; then
    if [[ "${BASH_REMATCH[1]}" == "0" ]]; then
        VERSION_NAME="1.0"
        if [[ "${BASH_REMATCH[2]}" != "0" ]]; then
            if [[ "${#BASH_REMATCH[2]}" -eq 1 ]]; then
                VERSION_NAME+="${BASH_REMATCH[2]}"
            else
                VERSION_NAME+=".${BASH_REMATCH[2]}"
            fi
        fi
    else
        VERSION_NAME="1.${BASH_REMATCH[1]}.${BASH_REMATCH[2]}"
    fi
    VERSION_NAME+=" Beta"
fi
echo "[OwlManager76] Found OwlManager76 ${VERSION_NAME} (${KIND}): $DL_URL"
echo "[OwlManager76] Expected SHA-256: $EXPECTED_SHA"

if [[ "$DRY_RUN" -eq 1 ]]; then
    exit 0
fi

# Pass through --uninstall directly if linux_run is available without unpacking
if ! command -v sha256sum >/dev/null 2>&1; then
    echo "[OwlManager76] ERROR: sha256sum is required." >&2
    exit 1
fi

if [[ "$KIND" == "run" ]]; then
    TMP_FILE="$TMP_DIR/OwlManager76-${VERSION}-linux.run"
    echo "[OwlManager76] Downloading one-click installer..."
    download_file "$DL_URL" "$TMP_FILE"
    ACTUAL_SHA="$(sha256sum "$TMP_FILE" | awk '{print $1}')"
    if [[ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]]; then
        echo "[OwlManager76] ERROR: SHA-256 mismatch! Expected $EXPECTED_SHA, got $ACTUAL_SHA" >&2
        exit 1
    fi
    echo "[OwlManager76] SHA-256 verified OK."
    chmod 755 "$TMP_FILE"
    bash "$TMP_FILE" "${FORWARD_ARGS[@]}"
else
    TMP_FILE="$TMP_DIR/OwlManager76-${VERSION}-linux.tar.gz"
    INSTALL_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/OwlManager76"
    for ((i=0; i<${#FORWARD_ARGS[@]}; i++)); do
        case "${FORWARD_ARGS[$i]}" in
            --dir) INSTALL_DIR="${FORWARD_ARGS[$((i+1))]}" ;;
            --dir=*) INSTALL_DIR="${FORWARD_ARGS[$i]#--dir=}" ;;
        esac
    done
    echo "[OwlManager76] Downloading portable archive..."
    download_file "$DL_URL" "$TMP_FILE"
    ACTUAL_SHA="$(sha256sum "$TMP_FILE" | awk '{print $1}')"
    if [[ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]]; then
        echo "[OwlManager76] ERROR: SHA-256 mismatch! Expected $EXPECTED_SHA, got $ACTUAL_SHA" >&2
        exit 1
    fi
    echo "[OwlManager76] SHA-256 verified OK."
    EXTRACT_TMP="$TMP_DIR/unpack"
    mkdir -p "$EXTRACT_TMP" "$INSTALL_DIR"
    tar -xzmf "$TMP_FILE" -C "$EXTRACT_TMP"
    SRC_ROOT="$(find "$EXTRACT_TMP" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
    cp -a "$SRC_ROOT"/. "$INSTALL_DIR"/
    chmod 755 "$INSTALL_DIR/launch_linux.sh"
    "$INSTALL_DIR/launch_linux.sh" --install-desktop || true
    exec "$INSTALL_DIR/launch_linux.sh"
fi

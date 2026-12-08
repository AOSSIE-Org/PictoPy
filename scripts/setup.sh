#!/bin/bash
# Stop at the first failing step, so a broken setup is never reported as complete.
set -Eeuo pipefail

# Get the directory of the script and resolve the repo root
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
REPO_ROOT="$( cd "$SCRIPT_DIR/.." && pwd )"

# Colors for terminal output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
NC='\033[0m'

trap 'echo -e "${RED}Setup failed at line ${LINENO}: ${BASH_COMMAND}${NC}" >&2' ERR

# The pinned backend dependencies (numpy, onnxruntime, scipy) only ship wheels up to 3.12.
PYTHON_VERSION="3.12"

echo -e "${YELLOW}Starting setup...${NC}"


# Detect OS
if [ -f "/etc/debian_version" ]; then
    echo -e "\e[33mDetected Debian-based Linux. Installing dependencies...\e[0m"
    sudo apt update
    sudo apt install -y \
        libwebkit2gtk-4.1-dev \
        build-essential \
        curl \
        wget \
        file \
        libxdo-dev \
        libssl-dev \
        libayatana-appindicator3-dev \
        librsvg2-dev
elif [ -f "/etc/fedora-release" ] || [ -f "/etc/redhat-release" ]; then
    echo -e "\e[33mDetected Fedora/RedHat-based Linux. Installing dependencies...\e[0m"
    # Explicit compilers: the "development-tools" group does not include gcc on Fedora.
    sudo dnf install -y \
        gcc \
        gcc-c++ \
        make \
        webkit2gtk4.1-devel \
        openssl-devel \
        curl \
        wget \
        file \
        libxdo-devel \
        libayatana-appindicator-gtk3-devel \
        librsvg2-devel
else
    echo -e "\e[31mUnsupported OS: $(uname). Please install system dependencies manually.\e[0m"
    exit 1
fi

# ---- Install uv (provides Python 3.12 independently of the distro's Python) ----
# Distro Pythons can be too new for the pinned dependencies, and source builds of 3.12 fail
# against OpenSSL 4 (Fedora 45+). uv's prebuilt interpreters avoid both problems.
if command -v uv &> /dev/null; then
    UV="$(command -v uv)"
else
    echo -e "${YELLOW}Installing uv...${NC}"
    # UV_NO_MODIFY_PATH keeps the installer from editing shell startup files.
    curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$HOME/.local/bin" UV_NO_MODIFY_PATH=1 sh
    UV="$HOME/.local/bin/uv"
fi
echo -e "${GREEN}Using $("$UV" --version) at $UV${NC}"


# ---- Install Rust (if not already installed) ----
if ! command -v rustc &> /dev/null; then
    echo -e "${RED}Rust is not installed. Installing...${NC}"
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
    . "$HOME/.cargo/env"
    rustup default stable
    rustup update
else
    echo -e "${GREEN}Rust is installed. Version: $(rustc --version)${NC}"
    # A distro-packaged Rust has no rustup to update it.
    if command -v rustup &> /dev/null; then
        echo -e "${YELLOW}Updating Rust...${NC}"
        rustup update
    fi
fi

if [ -f "$HOME/.cargo/env" ]; then
    . "$HOME/.cargo/env"
fi

# ---- Node.js is a prerequisite: npm runs this script ----
if ! command -v node &> /dev/null; then
    echo -e "${RED}Node.js is not installed. Install the LTS release from https://nodejs.org and re-run.${NC}"
    exit 1
fi
echo -e "${GREEN}Node.js is installed. Version: $(node --version)${NC}"
echo -e "${GREEN}npm version: $(npm --version)${NC}"


# Recreates a service's virtual environment with uv-managed Python and installs its requirements.
create_venv() {
    local service_dir="$1" venv_dir="$2"
    cd "$REPO_ROOT/$service_dir"
    rm -rf "$venv_dir"
    "$UV" venv --seed --managed-python --python "$PYTHON_VERSION" "$venv_dir"
    "$venv_dir/bin/python" -m pip install -r requirements.txt
}

# ---- Set up the backend ----
echo -e "${YELLOW}Setting up backend...${NC}"
create_venv backend .env
# Pinned linters, including mypy, so the pre-commit hooks match CI.
"$REPO_ROOT/backend/.env/bin/python" -m pip install -r requirements-lint.txt

# ---- Set up the sync-microservice ----
echo -e "${YELLOW}Setting up sync-microservice...${NC}"
create_venv sync-microservice .sync-env

# ---- Set up the frontend ----
echo -e "${YELLOW}Setting up frontend...${NC}"
cd "$REPO_ROOT/frontend"
npm install
cd "$REPO_ROOT/frontend/src-tauri"
cargo build || { echo -e "${RED}Cargo build failed in src-tauri. Please check your Tauri setup.${NC}"; exit 1; }
cd "$REPO_ROOT"

echo -e "${GREEN}Setup complete!${NC}, restart the terminal to apply changes."

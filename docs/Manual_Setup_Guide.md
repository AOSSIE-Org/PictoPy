# Manual Setup Guide

## Initial Steps

### 1. Fork the PictoPy repository: <https://github.com/AOSSIE-Org/PictoPy>

### 2. Open your Terminal (Linux/MacOS) or Powershell (Windows)

### 3. Clone your forked repository

```bash
git clone https://github.com/yourUsername/PictoPy
```

### 4. Change to the repository directory

```bash
cd PictoPy
```

### 5. Add the main repository as "upstream"

```bash
git remote add upstream https://github.com/AOSSIE-Org/PictoPy
```

## Prerequisites

### Python 3.12

The backend and sync-microservice need **Python 3.12**. Newer versions (3.13 and later) do not work yet, because some pinned dependencies do not publish packages for them. Each service gets its own virtual environment (`venv`), so the Python version only matters when you create it.

Use **one** of the two options below.

#### Option A: Python 3.12 from your system

Use this if your operating system provides Python 3.12:

| System | Install command | Python command used below |
| --- | --- | --- |
| Ubuntu 24.04 | `sudo apt install python3.12 python3.12-venv` | `python3.12` |
| Fedora | `sudo dnf install python3.12` | `python3.12` |
| macOS (Homebrew) | `brew install python@3.12` | `python3.12` |
| Windows | `winget install Python.Python.3.12`, or the installer from [python.org](https://www.python.org/downloads/) | `py -3.12` |

> **Windows ARM64 (Snapdragon):** Install the **x64 (64-bit)** Python 3.12 build (for example, `winget install Python.Python.3.12 --architecture x64`) rather than a native `arm64` Python build. Windows 11 runs x64 Python cleanly via emulation, whereas several pinned dependencies (such as `bcrypt==3.2.0` and `httptools==0.6.4`) do not publish `win_arm64` wheels yet.

#### Option B: Python 3.12 through uv

Use this if your system does not provide Python 3.12, for example Debian 12 or 13, Ubuntu 26.04, or Arch Linux. [uv](https://docs.astral.sh/uv/) downloads a standalone Python 3.12 without changing your system Python.

Install uv:

- **Linux/macOS:**

  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

- **Windows (Powershell):**

  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```

Open a new terminal afterwards, then check that it works:

```bash
uv --version
```

> **Windows ARM64 (Snapdragon):** Use `--python cpython-3.12-windows-x86_64` when creating virtual environments with `uv` below so it uses the x64 Python 3.12 interpreter instead of native `win_arm64`.

## Tauri Frontend Setup

1. **Install Tauri prerequisites based on your OS using this** [guide](https://tauri.app/start/prerequisites/).

   > **Windows ARM64 (Snapdragon):** In Visual Studio Build Tools, include the **C++ ARM64 build tools** (`Microsoft.VisualStudio.Component.VC.Tools.ARM64`) alongside **Desktop development with C++** and the Windows 11 SDK, and make sure your Rust toolchain (`aarch64-pc-windows-msvc` or `x86_64-pc-windows-msvc`) has its matching MSVC compiler tools installed.

2. **Navigate to the Frontend Directory:** Open your terminal and use `cd` to change directories:

   ```bash
   cd frontend
   ```

3. **Install Dependencies:**

   ```bash
   npm install
   ```

4. **Start the Tauri desktop app in development mode:**

   ```bash
   npm run tauri dev
   ```

## Python (FastAPI) Backend Setup Steps

> **Note:** Make sure you have completed one of the Python 3.12 options in the Prerequisites section above. On Windows, use Powershell for the setup, not Command Prompt.

1. **Navigate to the Backend Directory:** Open your terminal and use `cd` to change directories:

   ```bash
   cd backend
   ```

2. **Create a Virtual Environment:**

   - **Option A (system Python), Linux/macOS:**

     ```bash
     python3.12 -m venv .env
     ```

   - **Option A (system Python), Windows:**

     ```powershell
     py -3.12 -m venv .env
     ```

   - **Option B (uv), any OS:**

     ```bash
     uv venv --seed --python 3.12 .env
     ```

   - **Option B (uv), Windows ARM64 (Snapdragon):**

     ```powershell
     uv venv --seed --python cpython-3.12-windows-x86_64 .env
     ```

3. **Activate the Virtual Environment:**

   - **Linux/macOS:**

     ```bash
     source .env/bin/activate
     ```

   - **Windows (Powershell):**

     ```powershell
     .env\Scripts\Activate.ps1
     ```

     If Powershell refuses to run the script, allow local scripts once with `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

4. **Install Dependencies:** The `requirements.txt` file lists required packages. Install them using pip:

   ```bash
   pip install -r requirements.txt
   ```

   > Local development keeps the CPU-only `onnxruntime` package. GPU acceleration is enabled per-platform in the release workflow, while the model recommendation step uses direct hardware detection instead of ONNX Runtime providers.

5. **Run the backend:** To start the backend in development mode, run this command while you are in the backend folder and the virtual environment is activated:

   ```bash
   fastapi dev --port 52123
   ```

   The server will start on `http://localhost:52123` by default. In test mode, the server will automatically restart if any errors are detected or if source files are modified.

   ![Server running screenshot](assets/screenshots/serverRunning.png)

## Sync-Microservice Setup Steps

> **Note:** Make sure you have completed one of the Python 3.12 options in the Prerequisites section above. On Windows, use Powershell for the setup, not Command Prompt.

1. **Navigate to the Sync-Microservice Directory:** Open your terminal and use `cd` to change directories:

   ```bash
   cd sync-microservice
   ```

2. **Create a Virtual Environment:**

   - **Option A (system Python), Linux/macOS:**

     ```bash
     python3.12 -m venv .sync-env
     ```

   - **Option A (system Python), Windows:**

     ```powershell
     py -3.12 -m venv .sync-env
     ```

   - **Option B (uv), any OS:**

     ```bash
     uv venv --seed --python 3.12 .sync-env
     ```

   - **Option B (uv), Windows ARM64 (Snapdragon):**

     ```powershell
     uv venv --seed --python cpython-3.12-windows-x86_64 .sync-env
     ```

3. **Activate the Virtual Environment:**

   - **Linux/macOS:**

     ```bash
     source .sync-env/bin/activate
     ```

   - **Windows (Powershell):**

     ```powershell
     .sync-env\Scripts\Activate.ps1
     ```

4. **Install Dependencies:** The `requirements.txt` file lists required packages. Install them using pip:

   ```bash
   pip install -r requirements.txt
   ```

5. **Run the sync-microservice:** To start the sync-microservice in development mode, run this command while you are in the sync-microservice folder and the virtual environment is activated:

   ```bash
   fastapi dev --port 52124
   ```

   The server will start on `http://localhost:52124` by default. In development mode, the server will automatically restart if any errors are detected or if source files are modified.

## Running the Complete Application

To run PictoPy in development mode with live data, all three services must run concurrently in separate terminal sessions. Open three terminals from the project root. On Windows, replace `source <env>/bin/activate` with `<env>\Scripts\Activate.ps1`.

1. **Terminal 1: Start the Backend Server (port 52123)**

   ```bash
   cd backend
   source .env/bin/activate
   fastapi dev --port 52123
   ```

2. **Terminal 2: Start the Sync-Microservice (port 52124)**

   ```bash
   cd sync-microservice
   source .sync-env/bin/activate
   fastapi dev --port 52124
   ```

3. **Terminal 3: Start the Frontend Desktop App**

   ```bash
   cd frontend
   npm run tauri dev
   ```

> **Note:** If the frontend is launched before the backend and sync services are up and listening, the desktop window will display *"Waiting for servers to start"*. Always ensure Terminals 1 and 2 are running with Terminal 3.

## Pre-commit Setup

The pre-commit hooks run `ruff`, `black`, and `mypy`. Install the same pinned versions CI uses into the backend virtual environment:

```bash
cd backend
source .env/bin/activate
pip install -r requirements-lint.txt
```

Keep the backend virtual environment activated when you run `git commit`, so the hooks can find these tools.

## Troubleshooting Common Issues

1. **Missing System Dependencies:** Some dependencies might need system-level libraries like `libGL.so.1`, which is often needed by OpenCV. Desktop installations usually have it already; minimal installations and containers may not. Install the appropriate packages based on your distribution:

   **Debian/Ubuntu:**

   ```bash
   sudo apt update
   sudo apt install -y libglib2.0-dev libgl1
   ```

    **Fedora/RedHat:**

    ```bash
    sudo dnf install -y glib2-devel mesa-libGL
    ```

    **Other Systems:** Consult your distribution's documentation for installation instructions.

2. **`gobject-2.0` Not Found Error:** Resolve this error by installing `libglib2.0-dev` on Debian/Ubuntu:

    **Debian/Ubuntu:**

    ```bash
    sudo apt install -y libglib2.0-dev pkg-config
    ```

    **Fedora/RedHat:**

    ```bash
    sudo dnf install -y glib2-devel pkgconf-pkg-config
    ```

    For other systems, consult your distribution's documentation.

3. **Dependency installation fails with compiler errors:** `pip` is trying to build packages from source, which usually means the virtual environment uses a Python version newer than 3.12 (or, on Windows ARM64, a native `win-arm64` Python build instead of `win-amd64`). Check with `python --version` (and `python -c "import sysconfig; print(sysconfig.get_platform())"` on Windows ARM64) inside the activated environment. If it is not Python 3.12 (or does not print `win-amd64` on Windows ARM64), delete the environment folder and recreate it using an x64 Python 3.12 build (`winget install Python.Python.3.12 --architecture x64` with `py -3.12`, or `uv venv --seed --python cpython-3.12-windows-x86_64 .env` / `.sync-env`).

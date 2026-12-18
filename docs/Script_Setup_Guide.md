# Setting Up using Script

The automated setup script supports **Windows (x64 and ARM64/Snapdragon)**, **Debian-based Linux (e.g., Ubuntu)**, and **Fedora/RedHat-based Linux**.

## Video Setup Guide

- [Windows](https://youtu.be/nNVAE4or280?si=j_y9Xn8Kra6tPHjw)
- [Ubuntu (Debian)](https://www.youtube.com/watch?v=a7I0ZRE-SHk)

> Note: Step 8 below is not mentioned in the video; please follow it as well.

## Prerequisites

- [NodeJS](https://nodejs.org/en) (LTS Version Recommended)
- [Git](https://git-scm.com/downloads) version control system
- **Linux only:** an account with `sudo` access, used to install system packages

You do not need to install Python yourself. On Linux, the script installs [uv](https://docs.astral.sh/uv/) and uses it to create the Python 3.12 virtual environments, whatever Python version your distribution ships. On Windows, the script installs Python 3.12 if it is missing. On Windows ARM64 (Snapdragon), `scripts/setup.ps1` detects ARM64 hardware, adds the ARM64 MSVC C++ build tools (`Microsoft.VisualStudio.Component.VC.Tools.ARM64`), downloads the `aarch64` Rust toolchain when Rust is missing, and uses x64 Python 3.12 so pinned wheels install cleanly without building from source.

## Steps Performed in the Video

1. Fork the PictoPy repository: <https://github.com/AOSSIE-Org/PictoPy>

2. Open your terminal (or Powershell with administrator privileges on Windows)

3. Clone your forked repository:

   ```bash
   git clone https://github.com/yourUsername/PictoPy
   ```

4. Change to the repository directory:

   ```bash
   cd PictoPy
   ```

5. Add the dev repository as "upstream":

   ```bash
   git remote add upstream https://github.com/AOSSIE-Org/PictoPy
   ```

6. Run the Automatic Setup:

   ```bash
   npm run setup
   ```

   > The setup script installs the CPU-only `onnxruntime` package for local development. The release workflow swaps in platform-specific GPU providers, and the onboarding recommendation uses hardware detection rather than ONNX Runtime provider detection.
   >
   > **Note:** This step can take a long time depending on your internet connection and system specifications. If the script seems to stop progressing after waiting for more than 10 minutes, press Enter in your terminal window to continue.

7. Start the Backend Server:

   ### Windows

   ```powershell
   cd .\backend
   .env\Scripts\Activate.ps1
   fastapi dev --port 52123
   ```

   ### Linux

   ```bash
   cd ./backend
   source .env/bin/activate
   fastapi dev --port 52123
   ```

8. Start the Sync-Microservice:

   Open a new terminal window, navigate to the project directory, and run:

   ### Windows (Sync-Microservice)

   ```powershell
   cd .\sync-microservice
   .sync-env\Scripts\Activate.ps1
   fastapi dev --port 52124
   ```

   ### Linux (Sync-Microservice)

   ```bash
   cd ./sync-microservice
   source .sync-env/bin/activate
   fastapi dev --port 52124
   ```

9. Start the Frontend Desktop App:

   Open a new terminal window, navigate to the project directory, and run:

   ```bash
   cd frontend
   npm run tauri dev
   ```

10. Pre-commit Setup:

    The pre-commit hooks run `ruff`, `black`, and `mypy`. The setup script installs the same pinned versions CI uses (from `backend/requirements-lint.txt`) into the backend virtual environment, so activate it before running `git commit`:

    ```bash
    cd backend
    source .env/bin/activate
    ```

    On Windows, activate it with `.env\Scripts\Activate.ps1` instead.

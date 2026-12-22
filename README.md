<!-- markdownlint-disable MD033 MD041 -->
<!-- Don't delete it -->
<div name="readme-top"></div>

<p align="center">
  <img src="docs/assets/readme-assets/banner.png" alt="PictoPy Banner" width="100%"/>
</p>

<!-- Organization/Project Social Handles -->
<p align="center">
<!-- Discord -->
<a href="https://discord.gg/hjUhu33uAn">
<img src="https://img.shields.io/discord/1022871757289422898?style=flat&logo=discord&logoColor=white&logoSize=auto&label=Discord&labelColor=5865F2&color=57F287" alt="Discord Badge"/></a>
&nbsp;&nbsp;
<!-- X (formerly Twitter) -->
<a href="https://x.com/aossie_org">
<img src="https://img.shields.io/twitter/follow/aossie_org" alt="X (formerly Twitter) Badge"/></a>
&nbsp;&nbsp;
<!-- LinkedIn -->
<a href="https://www.linkedin.com/company/aossie/">
  <img src="https://img.shields.io/badge/LinkedIn-black?style=flat&logo=LinkedIn&logoColor=white&logoSize=auto&color=0A66C2" alt="LinkedIn Badge"></a>
&nbsp;&nbsp;
<!-- Youtube -->
<a href="https://www.youtube.com/@AOSSIE-Org">
  <img src="https://img.shields.io/youtube/channel/subscribers/UCKVVLbawY7Gej_3o2WKsoiA?style=flat&logo=youtube&logoColor=white%20&logoSize=auto&labelColor=FF0000&color=FF0000" alt="Youtube Badge"></a>
</p>

<p align="center">
  <strong>Download:</strong>&nbsp;&nbsp;&nbsp;
  <a href="https://github.com/AOSSIE-Org/PictoPy/releases/latest/download/PictoPy_1.1.0_x64-setup.exe"><img src="docs/assets/readme-assets/btn-windows.svg" alt="Windows download button" height="34" align="absmiddle" /></a>
  &nbsp;&nbsp;
  <a href="https://github.com/AOSSIE-Org/PictoPy/releases/latest/download/PictoPy_aarch64.app.tar.gz"><img src="docs/assets/readme-assets/btn-macos.svg" alt="macOS download button" height="34" align="absmiddle" /></a>
  &nbsp;&nbsp;
  <a href="https://github.com/AOSSIE-Org/PictoPy/releases/latest/download/PictoPy_1.1.0_amd64.deb"><img src="docs/assets/readme-assets/btn-debian.svg" alt="Debian download button" height="34" align="absmiddle" /></a>
  &nbsp;&nbsp;
  <a href="https://github.com/AOSSIE-Org/PictoPy/releases/latest"><img src="docs/assets/readme-assets/btn-github.svg" alt="GitHub Releases button" height="34" align="absmiddle" /></a>
</p>

# PictoPy

**PictoPy is an open-source, privacy-first AI photo management application built for the desktop - featuring on-device face recognition, object detection, and smart search, with zero data leaving your machine.**

PictoPy brings the intelligence of modern AI photo management to your local machine, without the privacy trade-offs of cloud-based alternatives. Built as a fully offline desktop application with Rust, React, and Python, PictoPy automatically groups faces across your library, tags photos with detected objects, and lets you search your pictures with simple words - all powered by state-of-the-art on-device models, without an internet connection or a subscription.

Find out more at [https://pictopy.aossie.org/](https://pictopy.aossie.org/).

## Features

### AI-powered

* Smart tagging based on detected faces and objects
* Advanced image analysis with object detection and facial recognition
* Smart search and retrieval

### Gallery management

* Album management with traditional gallery features
* Cross-platform compatibility

### Privacy & performance

* Privacy-focused design with fully offline functionality
* Optional export of tags, faces and embeddings into your PNG files, so they travel with your photos
* Efficient data handling and parallel processing

## Demonstration

<p align="center">
  <a href="https://youtu.be/RWp-9xT9jow?si=c1vNO5cDgI4GYM6y">
    <img src="docs/assets/readme-assets/demo.png" alt="PictoPy Demonstration">
  </a>
</p>

## Technology Stack

| Component         | Technology           |
| ----------------- | -------------------- |
| Frontend          | React                |
| Desktop Framework | Tauri                |
| Backend           | Rust, Python         |
| Database          | SQLite               |
| Image Processing  | OpenCV, ONNX Runtime |
| Object Detection  | YOLOv11              |
| Face Recognition  | FaceNet              |
| API Framework     | FastAPI              |
| State Management  | Redux Toolkit        |
| Styling           | Tailwind CSS         |
| Routing           | React Router         |
| UI Components     | ShadCN               |
| Build Tool        | Vite                 |
| Type Checking     | TypeScript           |

## High Level Architecture

<div align="center">
  <img src="docs/assets/readme-assets/architectual-design-light.svg#gh-light-mode-only" alt="PictoPy architecture diagram"/>
  <img src="docs/assets/readme-assets/architectual-design-dark.svg#gh-dark-mode-only" alt="PictoPy architecture diagram"/>
</div>

## Development

### Setup

1. Setup Using Script (Recommended for Windows, Debian-based OS like Ubuntu, and Fedora/RedHat-based OS): [Guide](docs/Script_Setup_Guide.md)
2. Setup Manually (Recommended for other OSes): [Guide](docs/Manual_Setup_Guide.md)

### Docs Website Setup

PictoPy documentation uses MkDocs with the Material theme and the Swagger UI plugin.

To set up and run the docs website on your local machine:

1. Ensure you have **Python 3** and **pip** installed. Navigate to the `/docs` folder.
2. Create a virtual environment:

   ```bash
   python -m venv .docs-env
   ```

3. Activate the virtual environment:

   ```bash
   # On macOS/Linux:
   source .docs-env/bin/activate
   # On Windows:
   .docs-env\Scripts\activate
   ```

4. Install the required Python packages:

   ```bash
   pip install -r requirements.txt
   ```

5. Start the local MkDocs server:

   ```bash
   mkdocs serve -f ../mkdocs.yml
   ```

6. Open your browser and navigate to: <http://127.0.0.1:8000>.

7. Edit Markdown files inside the `docs/` folder. The site will automatically reload when changes are saved.

8. To build the static site for production deployment, run:

   ```bash
   mkdocs build -f ../mkdocs.yml
   ```

### Working with AI Coding Agents

If you use Claude Code, Cursor, Copilot, Codex, or Gemini CLI, this repository ships
committed configuration so your agent already knows our conventions — the formatting rules,
the layering, and the checks CI runs. There is nothing to install.

Start with `AGENTS.md` at the repository root. Ready-made playbooks for common tasks
(adding an endpoint, adding a frontend feature, running every pre-PR check) live in
`agent-kit/`.

See [docs/ai-contributing.md](docs/ai-contributing.md) for the full explanation, including
how to add rules and playbooks of your own.

You remain the author of everything you submit — read your diff before opening a PR.

### Code Comments

Keep comments to one or two lines that say *why*. Three or four are fine for a section
separator or a reason that needs the room. A bot checks the Python, JavaScript, TypeScript
and Rust comments your PR adds or edits. It links to blocks of four or more lines so you
can trim them. It never blocks the merge.

### Testing

#### Frontend

```bash
cd frontend
npm test
```

#### Backend

- FastAPI

  ```bash
  cd backend
  pytest
  ```

- Tauri

  ```bash
  cd frontend/src-tauri/
  cargo test
  ```

### Building for Production

Create Signing Keys for tauri using the command:

```bash
npm run tauri signer generate
```

Set the public key in tauri.conf.json as pubkey and private key and password in Environment Variables(of your terminal) as TAURI_SIGNING_PRIVATE_KEY and TAURI_SIGNING_PRIVATE_KEY_PASSWORD

As an **example** of the private key would look like this:

```bash
TAURI_SIGNING_PRIVATE_KEY=<your private key>
```

```bash
TAURI_SIGNING_PRIVATE_KEY_PASSWORD=<your key password>
```

```bash
npm run tauri build
```

### Release Management

PictoPy maintains version strings in three manifest files that must always stay in sync:

- `package.json` (root)
- `frontend/package.json`
- `frontend/src-tauri/Cargo.toml`

> **Note:** `frontend/src-tauri/tauri.conf.json` does not hold a version field in Tauri v2 - it inherits the version directly from `Cargo.toml` automatically.

A version bump script at `scripts/bump-version.mjs` acts as the single source of truth. To bump the version across all three files at once, run from the repository root:

```bash
npm run version:bump -- <version>
```

For example:

```bash
npm run version:bump -- 1.2.0
```

The version must follow the `X.Y.Z` format (digits only, no `v` prefix). The script will validate the format, read and verify all three files before writing anything, then print a summary of each file updated.

After running the script, regenerate the Cargo lock file:

```bash
cd frontend/src-tauri
cargo check
```

> **Note:** The `--` separator between `version:bump` and the version number is required by npm to forward the argument to the underlying script.

#### Automated release prep

When a release is approaching, trigger the release prep workflow from the GitHub Actions tab:

1. Go to **Actions → Release Prep → Run workflow**
2. Enter the target version in `X.Y.Z` format (no `v` prefix)
3. The workflow will open a PR that includes:
   - Version bumped across all manifest files
   - A draft `CHANGELOG.md` entry scaffolded from merged PRs since the last release, grouped by label
4. Review the PR, clean up the CHANGELOG entry prose, and merge
5. Create the GitHub Release with tag `v<version>` to trigger the build pipeline

#### Release validation (CI gate)

`build-and-release.yml` includes a `validate-changelog` job that runs on every release trigger. It checks that `CHANGELOG.md` contains a `## [X.Y.Z]` entry matching the release tag before the publish step is allowed to proceed. If the entry is missing, the release is blocked. Always merge the release prep PR before creating the GitHub Release.

### Additional Resources

- [Tauri Documentation](https://tauri.app/start/)
- [React Documentation](https://reactjs.org/docs/getting-started.html)
- [FastAPI Documentation](https://fastapi.tiangolo.com/)

If you encounter any issues, please check the respective documentation for Tauri, React, and FastAPI. For persistent problems, feel free to open an issue in the project repository.

## Want to Contribute?

<a href="https://discord.gg/hjUhu33uAn"><img src="https://img.shields.io/discord/1022871757289422898?style=flat&logo=discord&logoColor=white&logoSize=auto&label=Discord&labelColor=5865F2&color=57F287" alt="Discord" height="30"></a>

1. First, join the **[Discord Server](https://discord.gg/hjUhu33uAn) (Go to Projects->PictoPy)** to chat with everyone.
2. For the contribution process, please check out our [CONTRIBUTING.md](./CONTRIBUTING.md) file.
3. Please do not open a PR for an issue that has not yet been reviewed and labelled by a maintainer. Wait for the maintainer to give a green light.

Don't forget to star this repository if you find it useful! ⭐

Our Code of Conduct: [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md)

## License

This project is licensed under the GNU General Public License v3.0.
See the [LICENSE](LICENSE) file for details.

## Thanks To All Contributors

Thanks a lot for spending your time helping PictoPy grow. Keep rocking 🥂

[![Contributors](https://contrib.rocks/image?repo=AOSSIE-Org/PictoPy)](https://github.com/AOSSIE-Org/PictoPy/graphs/contributors)

© 2026 AOSSIE

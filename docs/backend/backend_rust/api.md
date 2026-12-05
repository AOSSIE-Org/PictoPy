# API Documentation

The Rust backend (Tauri v2) provides the following IPC commands registered in `frontend/src-tauri/src/main.rs` that can be invoked from the frontend via `@tauri-apps/api/core`:

Commands returning `Result<T, String>` resolve the returned `Promise` with `T` on `Ok(T)` and reject with the error string on `Err(String)`. Commands returning `Option<T>` (or `Result<Option<T>, String>`) resolve with `T` on `Some(T)` and resolve with `null` on `None` (without rejecting). Tauri automatically maps camelCase JavaScript argument keys to snake_case Rust parameter names.

## get_resources_folder_path

- **Description**: Retrieves the path to the server resources directory.
- **Rust Signature**: `pub fn get_resources_folder_path(handle: tauri::AppHandle) -> Result<String, String>`
- **Source**: `frontend/src-tauri/src/services/mod.rs`
- **Parameters**: _None_
- **Returns**: `Result<String, String>` (`Promise<string>`)

### Usage Example

```typescript
// In your frontend JavaScript/TypeScript code:
import { invoke } from "@tauri-apps/api/core";

// Example: Get server path
const resourcesFolderPath = await invoke<string>("get_resources_folder_path");
console.log("Resources folder path:", resourcesFolderPath);
```

### Cross-Platform Support

The API provides cross-platform support using Tauri's unified `AppHandle.path().resolve(..., BaseDirectory::Resource)` for path resolution across Windows, macOS, and Linux.

## open_image_file

- **Description**: Opens a media file in the operating system's default viewer using `tauri_plugin_opener`. Before opening, the command canonicalizes the path, confirms it is a file, verifies the extension against the Python backend (`/config/supported-extensions`), and confirms the file is inside a configured library folder (`/folders/all-folders`).
- **Rust Signature**: `pub async fn open_image_file(app: tauri::AppHandle, path: String) -> Result<(), String>`
- **Source**: `frontend/src-tauri/src/commands.rs`
- **Parameters**:
  - `path` (`string`, required): Filesystem path of the image or video file to open.
- **Returns**: `Result<(), String>` (`Promise<void>`)

### Usage Example

```typescript
import { invoke } from "@tauri-apps/api/core";

await invoke<void>("open_image_file", { path: "/path/to/photo.jpg" });
```

## tunnel_start

- **Description**: Starts an SSH reverse tunnel exposing a local sharing server port to a public HTTPS URL (currently via `localhost.run` with a 30-second discovery timeout), or returns the existing URL if a tunnel is already active. The child `ssh` process is tracked in `TunnelState` and terminated when the app exits.
- **Rust Signature**: `pub async fn tunnel_start(app: AppHandle, state: State<'_, TunnelState>, port: u16) -> Result<String, String>`
- **Source**: `frontend/src-tauri/src/services/tunnel.rs`
- **Parameters**:
  - `port` (`number`, required): Local port (`u16`) of the sharing server to forward.
- **Returns**: `Result<String, String>` (`Promise<string>`) — Resolves with the public HTTPS tunnel URL.

### Usage Example

```typescript
import { invoke } from "@tauri-apps/api/core";

async function startShareTunnel(port: number): Promise<string> {
  return invoke<string>("tunnel_start", { port });
}
```

## tunnel_stop

- **Description**: Terminates the active SSH reverse tunnel child process and clears `TunnelState`. Safe to call when no tunnel is running.
- **Rust Signature**: `pub async fn tunnel_stop(state: State<'_, TunnelState>) -> Result<(), String>`
- **Source**: `frontend/src-tauri/src/services/tunnel.rs`
- **Parameters**: _None_
- **Returns**: `Result<(), String>` (`Promise<void>`)

### Usage Example

```typescript
import { invoke } from "@tauri-apps/api/core";

await invoke<void>("tunnel_stop");
```

## tunnel_status

- **Description**: Checks whether an SSH reverse tunnel is currently active and returns its public HTTPS URL if available.
- **Rust Signature**: `pub fn tunnel_status(state: State<'_, TunnelState>) -> Result<Option<String>, String>`
- **Source**: `frontend/src-tauri/src/services/tunnel.rs`
- **Parameters**: _None_
- **Returns**: `Result<Option<String>, String>` (`Promise<string | null>`) — Resolves with the public URL on `Some(String)`, or `null` on `None` if no tunnel is running or the process has exited.

### Usage Example

```typescript
import { invoke } from "@tauri-apps/api/core";

const activeUrl = await invoke<string | null>("tunnel_status");
if (activeUrl) {
  console.log("Active tunnel URL:", activeUrl);
}
```

## open_model_manager

- **Description**: Opens the secondary `model-manager` webview window (`index.html?route=/model-manager`, titled `"Settings - Model Manager"`, initial and minimum inner size `1023x632`). If the window is already open, it is shown and focused.
- **Rust Signature**: `async fn open_model_manager(app: tauri::AppHandle) -> Result<(), String>`
- **Source**: `frontend/src-tauri/src/main.rs`
- **Parameters**: _None_
- **Returns**: `Result<(), String>` (`Promise<void>`)

### Usage Example

```typescript
import { invoke } from "@tauri-apps/api/core";

await invoke<void>("open_model_manager");
```

## get_close_to_tray

- **Description**: Reads the `close_to_tray` user preference from `settings.json` via `tauri_plugin_store` (defaults to `true` when unset).
- **Rust Signature**: `fn get_close_to_tray(app: tauri::AppHandle) -> Result<bool, String>`
- **Source**: `frontend/src-tauri/src/main.rs`
- **Parameters**: _None_
- **Returns**: `Result<bool, String>` (`Promise<boolean>`)

### Usage Example

```typescript
import { invoke } from "@tauri-apps/api/core";

const closeToTray = await invoke<boolean>("get_close_to_tray");
```

## set_close_to_tray

- **Description**: Persists the `close_to_tray` preference in `settings.json` via `tauri_plugin_store`, controlling whether closing the `main` window hides it to the system tray instead of exiting.
- **Rust Signature**: `fn set_close_to_tray(app: tauri::AppHandle, enabled: bool) -> Result<(), String>`
- **Source**: `frontend/src-tauri/src/main.rs`
- **Parameters**:
  - `enabled` (`boolean`, required): Whether closing the `main` window hides it to the system tray instead of exiting.
- **Returns**: `Result<(), String>` (`Promise<void>`)

### Usage Example

```typescript
import { invoke } from "@tauri-apps/api/core";

await invoke<void>("set_close_to_tray", { enabled: true });
```

## enable_autostart

- **Description**: Enables automatic launch on system login via `tauri_plugin_autostart` (configured with `--minimized` so the window starts hidden in the tray).
- **Rust Signature**: `fn enable_autostart(app: tauri::AppHandle) -> Result<(), String>`
- **Source**: `frontend/src-tauri/src/main.rs`
- **Parameters**: _None_
- **Returns**: `Result<(), String>` (`Promise<void>`)

### Usage Example

```typescript
import { invoke } from "@tauri-apps/api/core";

await invoke<void>("enable_autostart");
```

## disable_autostart

- **Description**: Disables automatic launch on system login via `tauri_plugin_autostart`.
- **Rust Signature**: `fn disable_autostart(app: tauri::AppHandle) -> Result<(), String>`
- **Source**: `frontend/src-tauri/src/main.rs`
- **Parameters**: _None_
- **Returns**: `Result<(), String>` (`Promise<void>`)

### Usage Example

```typescript
import { invoke } from "@tauri-apps/api/core";

await invoke<void>("disable_autostart");
```

## is_autostart_enabled

- **Description**: Checks whether automatic launch on system login is currently enabled.
- **Rust Signature**: `fn is_autostart_enabled(app: tauri::AppHandle) -> Result<bool, String>`
- **Source**: `frontend/src-tauri/src/main.rs`
- **Parameters**: _None_
- **Returns**: `Result<bool, String>` (`Promise<boolean>`)

### Usage Example

```typescript
import { invoke } from "@tauri-apps/api/core";

const autostartEnabled = await invoke<boolean>("is_autostart_enabled");
```

## take_pending_memory

- **Description**: Retrieves and clears any pending daily memory announcement buffered by the Rust memory curation task before the frontend event listener mounted.
- **Rust Signature**: `pub fn take_pending_memory(app: AppHandle) -> Option<Value>`
- **Source**: `frontend/src-tauri/src/memories.rs`
- **Parameters**: _None_
- **Returns**: `Option<Value>` (`Promise<PendingMemory | null>`) — Resolves with the pending announcement payload on `Some(Value)`, or resolves with `null` on `None` if no announcement is waiting (does not reject).

### Usage Example

```typescript
import { invoke } from "@tauri-apps/api/core";

interface PendingMemory {
  memory_id: string;
  title: string;
  subtitle: string | null;
  image_count: number;
  video_count: number;
}

const pending = await invoke<PendingMemory | null>("take_pending_memory");
if (pending) {
  console.log("Pending memory:", pending.title);
}
```

## open_memory

- **Description**: Unminimizes, shows, and focuses the `main` window (if present) and emits the `memory:open` event with `{ memory_id }` so the frontend navigates to that memory.
- **Rust Signature**: `pub fn open_memory(app: AppHandle, memory_id: String) -> Result<(), String>`
- **Source**: `frontend/src-tauri/src/memories.rs`
- **Parameters**:
  - `memoryId` (`string`, required): Memory ID to open (maps to Rust `memory_id`).
- **Returns**: `Result<(), String>` (`Promise<void>`)

### Usage Example

```typescript
import { invoke } from "@tauri-apps/api/core";

await invoke<void>("open_memory", { memoryId: "memory-uuid" });
```

## Background IPC Events

In addition to `invoke` commands, `frontend/src-tauri/src/memories.rs` emits events from Rust to the frontend webview:

| Event Name | Direction | Payload | Description |
| --- | --- | --- | --- |
| `memory:pending` | Rust -> Frontend | `PendingMemory` (`memory_id`, `title`, `subtitle`, `image_count`, `video_count`) | Emitted when daily memory curation surfaces a memory; also buffered for `take_pending_memory`. |
| `memory:open` | Rust -> Frontend | `{ memory_id: string }` | Emitted by `open_memory` to instruct the frontend to open the specified memory. |

### Listening to Events

Subscribe using `listen` from `@tauri-apps/api/event` alongside a one-time `take_pending_memory` call on mount, and unregister each asynchronous subscription during cleanup:

```typescript
import { useEffect } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";

interface PendingMemory {
  memory_id: string;
  title: string;
  subtitle: string | null;
  image_count: number;
  video_count: number;
}

useEffect(() => {
  let cancelled = false;

  const subscriptions = [
    listen<PendingMemory>("memory:pending", (event) => {
      console.log("New memory ready:", event.payload);
    }),
    listen<{ memory_id: string }>("memory:open", (event) => {
      console.log("Open memory:", event.payload.memory_id);
    }),
  ];

  // Recover an announcement emitted before listeners mounted.
  void invoke<PendingMemory | null>("take_pending_memory")
    .then((memory) => {
      if (!cancelled && memory) {
        console.log("Pending memory:", memory);
      }
    })
    .catch(() => {});

  return () => {
    cancelled = true;
    subscriptions.forEach((subscription) => {
      void subscription.then((unlisten) => unlisten()).catch(() => {});
    });
  };
}, []);
```

This backend provides essential desktop integration, file opening, reverse tunneling, window management, autostart, and memory notification functionality for the Tauri application.

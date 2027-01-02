# Receiving Photos from a Phone

PictoPy can receive photos and videos from a phone on the same Wi-Fi. The phone scans a QR code, and everything happens in its browser: there is no app to install and nothing leaves the local network.

This page is for developers. It covers the backend and the page that the phone opens: how a session works, how a file is saved without ever being half there, both APIs, and what happens when something goes wrong halfway. Interruptions are the normal case here, because phones lock themselves, Wi-Fi drops and laptops are closed, so most of the code is about them.

## What it does

1. The desktop app starts a **session**. The backend opens a listener and returns a link and a 4-digit code, which the app shows as a QR code and a number.
2. The phone opens the link, and the person types in the code.
3. The person chooses files. The desktop shows the name of the phone, the number of files and their size, and somebody clicks **Accept**.
4. The phone describes every file. PictoPy answers which ones it needs, because files that are already on this computer are not sent again.
5. The phone sends each file in pieces. PictoPy checks the complete file and moves it into the `PictoShare` folder.
6. `PictoShare` is a folder of the library like any other, so the new photos are indexed and show up in the gallery.

## Architecture

```mermaid
flowchart TB
    Desktop["Desktop app"]
    Page["Phone<br/>upload.html in the browser"]

    subgraph Backend process
        Main["Main backend<br/>localhost:52123"]
        Util["utils/receive.py<br/>starts, watches over and ends a session"]
        Server["Receive server<br/>0.0.0.0:52130"]
        Registry["registry.py<br/>the one session"]
        Uploads["uploads.py<br/>the files of the session"]
        Library["library.py<br/>is it already here?"]
        Cleanup["cleanup.py<br/>locks and leftovers"]
        Storage["storage.py<br/>everything on the disk"]
    end

    Incoming[("receiving/")]
    Share[("PictoShare/")]
    DB[("SQLite")]

    Desktop -- "/receive/sessions" --> Main
    Page -- "/r/…" --> Server
    Main --> Util
    Server -- "started and<br/>stopped by" --- Util
    Util --> Registry
    Util --> Cleanup
    Server --> Registry
    Server --> Uploads
    Uploads --> Library
    Uploads --> Storage
    Cleanup --> Storage
    Library -. "only reads" .-> DB
    Storage --> Incoming
    Storage --> Share
    Share -. "indexed like any other folder" .-> DB
```

Receiving has a listener of its own, next to the ones PictoPy already has:

| Process | Address | Reachable from |
| --- | --- | --- |
| Main backend | `localhost:52123` | this machine only |
| Sync microservice | `localhost:52124` | this machine only |
| Receive server | `0.0.0.0:52130` | any device that can route here, only during a session |

Like the [album share server](album-sharing.md), it is a **second FastAPI app inside the backend process**. The main backend is never bound beyond localhost, because it exposes shutdown, delete and metadata routes. The receive server has nothing but the routes under `/r/`.

## Where the code lives

| Module | Job |
| --- | --- |
| `app/routes/receive.py` | The API for the desktop app |
| `app/utils/receive.py` | Starts a session, watches over it, ends it, and describes it to the desktop |
| `app/receive/registry.py` | The one active session, in memory only: its secrets, state, phone and deadline |
| `app/receive/server.py` | The listener: its port, start and stop, and how many connections it takes |
| `app/receive/app.py` | The FastAPI app of the listener |
| `app/receive/seal.py` | Opens what the phone sealed |
| `app/receive/speed.py` | How fast files are arriving |
| `app/receive/routes.py` | The routes a phone can reach |
| `app/receive/templates/upload.html` | The page the phone opens, with its script and styles in one file |
| `app/receive/static/` | What the page loads: the logo, `worker.js`, which hashes and seals, and `noble.js`, the library it uses for that |
| `app/receive/uploads.py` | The files of a session: what was promised, what has arrived, what is safe |
| `app/receive/storage.py` | Everything done to the disk: names, writing, checking, moving |
| `app/receive/library.py` | Whether a file is already on this computer. Only ever reads |
| `app/receive/cleanup.py` | Locks the folder of a session, and deletes what an interrupted one left |

Within `app/receive/`, the modules depend on each other in one direction only: `seal.py`, `speed.py` and `storage.py` import nothing from the others, and only `routes.py`, `app.py` and `server.py` know about HTTP.

**There is no database table.** A session, its secrets and its list of files are in memory, so none of them can outlive PictoPy, and neither the link nor the code ever reaches the disk.

## A session

There is at most one session at a time.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> waiting_for_phone: QR code is shown
    waiting_for_phone --> phone_connected: right code
    waiting_for_phone --> wrong_code: 5 wrong codes
    phone_connected --> awaiting_accept: files are chosen
    awaiting_accept --> receiving: Accept
    awaiting_accept --> declined: Decline
    receiving --> completed: everything is sent
    receiving --> cancelled: stopped on the phone
    receiving --> disk_full: no space left
```

The first four states are live. In the others the session is over:

| State | How it ends there |
| --- | --- |
| `completed` | The phone said that it is done |
| `declined` | The desktop declined |
| `stopped` | The desktop stopped it, PictoPy quit, or the listener died |
| `cancelled` | The phone stopped it |
| `disk_full` | A drive ran full while a file was being written |
| `expired` | Nothing happened for ten minutes, or for an hour while somebody was choosing photos |
| `wrong_code` | Five wrong codes |

`stopped` and `expired` can follow any live state, and `cancelled` can follow any of them once a phone is connected. **The first reason counts:** ending a session that is over changes nothing.

A session that is still waiting for its phone is replaced by a new one, and its QR code stops working at once. While a phone is connected, a new session is refused, so opening the dialog twice cannot cut off a transfer.

`ReceiveSession` is a frozen dataclass. Every change replaces the whole object under a lock, so a thread that holds one never sees it half updated.

### Time limits

| What | How long | Constant |
| --- | --- | --- |
| Every step has to follow the one before | 10 minutes | `_STEP_TIMEOUT` in `registry.py` |
| Except for choosing. Going through years of photos takes its time, and an iPhone first has to get long videos ready | 1 hour | `_CHOOSING_TIMEOUT` in `registry.py` |
| A quiet phone is shown as paused | after 10 seconds | `_PAUSED_AFTER` in `registry.py` |
| A request that stops arriving is given up | after 15 seconds | `_SILENCE_SECONDS` in `routes.py` |
| A connection that asks nothing is closed | after 15 to 30 seconds | `_SILENCE_SECONDS` in `server.py` |
| The phone asks for the status while it sends | every 2 seconds | `CONTACT_SECONDS` in `upload.html` |
| The listener stays open after a session, so the phone can ask how it ended. Longer than `SILENCE_SECONDS` in `upload.html`, after which the phone asks again | 30 seconds | `_GOODBYE_SECONDS` in `utils/receive.py` |
| Quitting PictoPy waits for a file that is being saved | at most 5 seconds | `_QUIT_SECONDS` in `utils/receive.py` |

During a transfer, every sign of life restarts the ten minutes: any request of the paired phone, every part of a piece that arrives, and a file that is being checked or saved. So slow Wi-Fi never looks like a lost phone, and a transfer can take as long as it needs. While somebody has yet to click **Accept**, the phone keeps asking for the status, and that does **not** extend the deadline. Neither does a request that comes a second time, because somebody could have recorded it.

Time is counted from when the computer was started, and not taken from its clock. So correcting the clock neither ends a session nor keeps it open. The time it spends asleep counts.

### Watching over it

`receive_util_create()` starts a session in a fixed order, under a lock:

1. Delete leftovers of earlier sessions.
2. Make and lock the folder of the new session.
3. Create a small file in `PictoShare`, to find out whether it can be written to. If not, the desktop hears it now and not after the first photo.
4. Stop the listener of the previous session if it is still up, and start a new one.
5. Start `_supervise()`, a task that runs until the session is over.

`_supervise()` looks at the session once a second, and [on Windows](#differences-between-systems) it also opens the port again if that got lost. When the session is over, however it ended, the task waits for files that are being saved, deletes everything unfinished, refreshes the library if anything was saved, waits those 30 seconds, closes the listener, and frees the memory that the session needed. Only its list of files stays until the next session, so that the desktop can still show the result. That is about 60 KB for 100 files.

Quitting PictoPy runs `receive_util_close()` first of all, before anything that waits for running work. A phone must not go on sending while the backend finishes indexing.

## Pairing and security

### Two checks, one on each side

1. **The phone proves that it can see the screen.** The QR code holds a random 256-bit token, and the page asks for the 4-digit code shown next to it. After five wrong codes the session is over.
2. **The desktop decides.** It shows the device name, the number of files and their total size, and nothing is sent before somebody clicks **Accept**. More than what was shown is refused later on.

The token is in the fragment of the link (`http://192.168.1.20:52130/r/#<token>`), which browsers never send to a server. The page doesn't send it either. It [proves that it has it](#sealing) with every request.

The phone also picks a random key of its own, which is part of that proof. PictoPy remembers the key that came with the right code, and from then on answers only this phone. Because the phone picked the key, it can repeat the request after a lost reply and still gets in. Each browser tab adds a number of its own, see [Two tabs](#the-phone-page).

The device name is only what the phone says about itself. Invisible characters are removed and it is cut to 40 characters, so it cannot disguise what the desktop shows.

### Sealing

The listener speaks plain HTTP. With HTTPS, every phone would show a full-page warning before the page, because no authority vouches for a private address, and people are right not to click past those. So the page encrypts by itself what it sends, with the token as the key. Both sides know it, and it never travels.

**Sealed** means encrypted with ChaCha20-Poly1305, which also notices any change. What is sent is a random nonce of 12 bytes, the encrypted content, and a tag of 16 bytes. Each request has up to two sealed parts:

| Part | Content | Sealed for |
| --- | --- | --- |
| The ticket, in the `X-Receive-Ticket` header | The phone's own key and the number of the tab, which say who is asking. That the ticket opens is the proof | This method and address, for example `PUT /r/files/3f0c…?offset=0` |
| The body, if there is one | The JSON, or a piece of a file | This ticket |

- **The ticket is checked before the body is read**, so what a stranger sends is never collected in memory.
- **A ticket may come twice.** When a connection breaks, some browsers send the same request again and don't tell the page, so PictoPy must not refuse it. Instead, [no request does anything twice](#the-api-for-the-phone). PictoPy does remember which tickets the phone has used. So what somebody recorded and sends again is no sign of life, cannot say that the phone is done, and does not take the place of a new piece.
- **Nothing can be recombined.** A ticket opens for one address only, and a body only together with its ticket.
- **The answers are not sealed.** They say how far a file is, never what it is called or what is in it.
- **What stays visible** is that a phone sends something to PictoPy, and how much.

### What protects against what

| Somebody who… | is stopped by |
| --- | --- |
| listens in on the Wi-Fi | [Sealing](#sealing) |
| sends again what they overheard | Nothing happens twice, and it does not keep the session open. Even a wrong code uses up only one try, however often it comes |
| guesses links | The 256-bit token. Every refusal is the same `404`, so guessing teaches nothing |
| has the link but not the code | Five tries, then the session is over |
| has both, and is not the owner of the phone | **Accept**, with the device name, the number of files and their size |
| comes after the first phone | The key in every ticket. The first phone notices nothing |
| runs another website in the browser of the phone | The ticket, which only the page can make, and no CORS |
| runs a website in a browser on the computer itself | The API for the desktop only answers PictoPy's own window, see [below](#the-api-for-the-desktop) |
| sends more than was accepted | The number of files and bytes is fixed once it was shown |
| sends `../../.bashrc` or `CON.jpg` | [Names are cleaned](#names) |
| sends a program called `photo.jpg`, or something that starts one when it is opened | The content has to be a photo or video, see [How a file is saved](#how-a-file-is-saved) |
| fills the disk or the memory | [Limits](#limits) that are checked before anything is stored |
| opens many connections and stays silent, or sends a request that never ends | The limits for connections. PictoPy goes on, and so does the phone, because one device cannot use them all |
| photographs the QR code **and** listens in | **Nothing**, see below |
| actively redirects traffic | **Nothing**, see below |

Two gaps remain. The page itself arrives over plain HTTP, so someone on the same network who redirects the traffic of the phone, at that very moment, could hand it a different page that gives the secret away. A self-signed certificate would not close this gap, because a person who has learned to click past the warning would click past the attacker's as well. And whoever has the secret can open everything, so someone who photographs the QR code and also records the Wi-Fi could read the photos. The user guide recommends a home network or a hotspot for private photos.

The page itself runs nothing but its own script and talks to nothing but this computer. That is enforced by a `Content-Security-Policy` with a new nonce for every request. The app serves no API documentation, and it has no CORS middleware.

## The API for the desktop

All of these are on the main backend, `localhost:52123`. The full schema is in the [API reference](api.md).

| Request | What it does | Refused with |
| --- | --- | --- |
| `POST /receive/sessions` | Starts a session | `409` while a phone is connected, `500` if the listener or the folder cannot be used |
| `GET /receive/sessions/current` | The latest session, also after it ended | `404` if there was none since PictoPy started |
| `POST /receive/sessions/{id}/accept` | Lets the phone send | `404` for another session, `409` if the phone is not waiting for an answer |
| `POST /receive/sessions/{id}/decline` | Turns the phone away | the same |
| `DELETE /receive/sessions/{id}` | Stops the session. Saved files stay | `404` for another session |

Only PictoPy's own window may use them. A browser on the same computer lets every website send requests to `localhost`, and one could read the secret in the QR code or accept files. So a request with the `Origin` of a website, or with any other name than `localhost` in its address, gets a `403`. The window's own origins are in `_OWN_ORIGINS` in `app/routes/receive.py`, and differ between the systems.

Accepting twice is fine and answers the same. The `id` is not a secret, which is why it may be part of an address that is logged. Every answer describes the whole session:

```json
{
  "success": true,
  "message": "Current receive session",
  "data": {
    "id": "3f0c9a5be1d24787",
    "state": "receiving",
    "is_paused": false,
    "code": null,
    "urls": [],
    "device_name": "iPhone",
    "file_count": 2,
    "total_bytes": 48211034,
    "bits_per_second": 186400000,
    "files": [
      { "name": "IMG_0412.JPG", "size": 3154210, "received": 3154210, "state": "saved", "reason": null },
      { "name": "IMG_0413.MOV", "size": 45056824, "received": 25165824, "state": "uploading", "reason": null }
    ],
    "saving_sessions": []
  }
}
```

- `code` and `urls` are only there while the session waits for a phone. Afterwards neither lets anyone in.
- `urls` has one entry for each network interface, best guess first, with the same ranking as [album sharing](album-sharing.md#pick-the-right-url). It is empty without a network.
- `urls` is worked out anew for every request, so it follows a computer that changes its network.
- `bits_per_second` is what arrived in the last five seconds, on average. It is 0 when nothing arrives.
- `saving_sessions` holds the `id` of every session with a file that is still being saved. An earlier one can be among them, because nobody has to wait for that before starting the next session. The desktop uses it to refresh the gallery at the right time.

## The API for the phone

These are on the receive server. All but the first two need a [ticket](#sealing) in the `X-Receive-Ticket` header, and all but the first three are only for the phone that entered the code. The bodies are sealed, and the answers are plain JSON.

| Request | Body | Answer |
| --- | --- | --- |
| `GET /r/` | | The page. Needs no ticket, because it says nothing about anyone |
| `GET /r/static/{name}` | | The logo and the two scripts of the page |
| `POST /r/hello` | `code`, `device_name` | The status |
| `GET /r/status` | | `state`, and how many files are `saved`, `duplicates` and `failed` |
| `POST /r/request` | `file_count`, `total_bytes` | The status. Only the first request counts |
| `POST /r/prepare` | `files`, each with `name`, `size`, `fingerprint`, `modified_ms` | `files` in the same order, each with `id`, `state`, `received`, `reason` |
| `PUT /r/files/{id}?offset=n` | A piece of the file | The file, as above |
| `POST /r/files/{id}/commit` | | The file, as above |
| `POST /r/done` | | The status. Still `receiving` while a file is being saved or another tab is sending |
| `POST /r/cancel` | | The status |

**Every request can be repeated safely.** The page relies on that: after a dropped connection it does not know whether the last request arrived, so it sends it again. Browsers do the same on their own. `TestRepeats` in `test_receive_upload.py` sends every request of a whole visit again after each step, and checks that nothing changes.

| Status | Meaning | What the page does |
| --- | --- | --- |
| `401` | Wrong code, with `tries_left` | Asks for the code again. After the last try it ends with "Too many wrong codes" |
| `404` | Nothing here for this phone, whatever the reason | Asks for the code when it was just opened. Later it ends with "This link no longer works" |
| `408` | The body stopped arriving, was altered on the way, or its session ended meanwhile | Tries again. If it is over, that request hears why |
| `409` | The session is not receiving. `detail` has its state | Ends, and says why |
| `413`, `422` | Too long, or not what was expected | Marks the file as failed. Before the transfer it ends with "Something went wrong" |
| Any, but without JSON | Something else answered at this address, for example the login page of a hotel | Tries again |

A body is read only after the sender has been checked. A piece whose ticket was used before is not read at all: the answer says how far the file is, and the page continues from there.

## How a file is saved

The phone may only show a ✓ once the last answer says `saved`.

```mermaid
sequenceDiagram
    participant P as Phone
    participant C as PictoPy
    P->>C: prepare: name, size, date, fingerprint
    C-->>P: uploading, with 0 bytes received
    loop until everything is there
        P->>C: a piece of at most 8 MB, and where it belongs
        C-->>P: how much is there now
    end
    P->>C: commit
    Note over C: Read the file again and compare the fingerprint
    Note over C: Is it a real photo or video?
    Note over C: Force it onto the disk, then move it into PictoShare
    C-->>P: saved
```

- **Every answer says how much has arrived**, and the phone continues from there. A dropped connection, a repeated piece and a reloaded page all recover the same way.
- **A piece is written once it has arrived completely.** One that does not continue exactly where the file ends is left out.
- **The fingerprint** is the SHA-256 of the SHA-256 of every 8 MB block. A browser can only hash what fits in its memory, which a long video does not.
- **The content is checked**, whatever the name says. A photo has to open with Pillow as a JPEG, PNG, GIF, BMP, TIFF or WebP. Pillow knows more formats, but starts another program for some of them, such as PostScript. A video has to start like an MP4, MOV or WebM file.
- **A damaged file** is received again, up to three times. Then it is marked as failed, and the others continue.

### What is on the disk, and what a crash leaves

| Step | On the disk | If PictoPy stops here |
| --- | --- | --- |
| Pieces arrive | `receiving/<session>/<file>.jpg` grows | It is deleted at the next start. The phone sends the file again from the beginning |
| The fingerprint and the content are checked | No change | The same |
| It gets the date of the original and is forced onto the disk | No change | The same |
| It gets its name in `PictoShare` | For an instant, one file with two names | The photo is saved. Only the temporary name is deleted |
| The folder is forced onto the disk | Only `PictoShare/IMG_1.jpg` | The photo is saved |
| The phone hears `saved` | No change | If it never heard it, it asks again and learns that the file is already there |

There is no step at which `PictoShare` holds half a photo. `test_receive_recovery.py` checks that by ending a real process before every single disk operation.

If `PictoShare` is on **another drive**, a file cannot simply be moved there. It is copied under a name that the library ignores (`.<session>-<file>.part`), checked against the fingerprint once more, and then renamed. What the copy already takes up is not counted a second time when the next file needs room (`receive_storage_needed_bytes()`). Only for an instant, while a copy starts, gets its name or fails, the drive can look fuller than it is. So a file that does not seem to fit is looked at again a moment later, before it is refused.

### States of a file

| State | Meaning |
| --- | --- |
| `uploading` | Not complete yet. `received` says where to continue |
| `saving` | Being checked and moved. Nothing else may touch it |
| `saved` | Safely in `PictoShare`, also after a power cut |
| `duplicate` | Already on this computer, so it is never sent |
| `failed` | Given up, with a `reason` |

| Reason | When |
| --- | --- |
| `unsupported` | The extension is not one the library opens |
| `empty` | 0 bytes |
| `too_large` | 4 GB or more |
| `not_accepted` | More files or bytes than the desktop agreed to |
| `no_space` | It does not fit, with 1 GB kept free. If `PictoShare` is on another drive, both need room for it. Also when a drive runs full halfway, which ends the session |
| `not_media` | The content is not a photo or video |
| `too_many_pixels` | A photo of more than about 179 megapixels, which Pillow refuses to open. Some phones can take one with 200 |
| `damaged` | The fingerprint did not match three times |
| `cannot_save` | The folders cannot be used, or three errors while writing |
| `interrupted` | The session ended before it was complete |

The first five are decided in `prepare`, before anything is sent. Asking about a failed file again gives it a new chance.

### Names

The name stays as close as possible to what the phone sent, because that is what somebody will look for. `receive_storage_clean_name()` changes only what some system refuses, and does so on every system, so that the folder can be copied between them:

- Only the part after the last `/` or `\` counts, in Unicode form NFC.
- Invisible characters and `<>:"|?*` become `_`.
- Dots and spaces at the start and the end are dropped.
- Names that Windows reserves, such as `CON.jpg`, get a `_` in front.
- Long names are cut to 130 bytes plus the extension, never in the middle of a character.

**Nothing is ever overwritten.** A second `IMG_1.jpg` becomes `IMG_1 (1).jpg`, also where the file system takes `img_1.JPG` for the same name. The path of a photo that was removed from the library but kept on the disk is skipped as well, because the library would hide a new photo there.

Hundreds of photos can have one name, because an iPhone calls every photo that is taken for a website `image.jpg`. So only the first try goes to the disk. If that name is taken, the names in the folder are read once, and the first free one is chosen from them.

## Where files are

| Place | What is there |
| --- | --- |
| `receiving/<session>/` in the data folder of PictoPy | Files that are still arriving. The library never looks there |
| `PictoShare` in the user's pictures folder | Complete files only, ready for the library |

`platformdirs` finds the pictures folder, which can have a translated name on Linux and be on another drive on Windows. If one of the folders in its path belongs to OneDrive, Dropbox, iCloud, Google Drive or a similar service, `PictoShare` goes into the home folder instead, because every received photo would otherwise be uploaded. The same happens if the pictures folder is a link to such a place. The names are in `_CLOUD_FOLDERS` in `app/config/settings.py`. A backup program that uploads the pictures folder from where it is cannot be noticed.

## Files that are already here

A file that is already on this computer is never sent (`app/receive/library.py`). Nothing is stored for this, so nothing can become outdated:

1. Once per session, the paths of all photos and videos in the library are grouped by their size, together with the files in `PictoShare`.
2. For a file the phone wants to send, only files with exactly the same size are read, which is rarely more than one.
3. Their fingerprint is compared with the one from the phone. It is remembered as long as the file stays the same.

All of this is forgotten after the session. With 100,000 photos in the library it takes about 26 MB.

Only exact copies count, whatever their name is. If the library cannot be read, the files in `PictoShare` are still compared, and at worst a photo is there twice. A photo that was removed from the library but kept on the disk is accepted again, because sending it is a way to bring it back.

## Into the library

PictoPy treats `PictoShare` like any other folder. When a session starts, `_refresh_library()` in `app/routes/receive.py` adds it to the library with `add_folder()`, or syncs it with `sync_folder()` if it is there already. That also picks up photos that were saved right before PictoPy last stopped. It is synced again at the end of a session that saved something. In between, the folder watcher of the sync microservice notices new files.

Saving never waits for the library, and an error there never fails a transfer. Tags and faces follow the AI Tagging switch of the folder, which is off for a new one.

## Clean first, then start

No session may leave anything behind, however it ends. The rule is simple: **a folder that nobody has locked is a leftover.**

Every session keeps a lock on the file `lock` in its folder. The operating system releases it when PictoPy stops, also after a crash or a power cut. `receive_cleanup_leftovers()` tries to lock every folder it finds, and deletes those where that works. It runs when PictoPy starts and before every session, and only then the QR code is shown. A normal end deletes the folder right away.

- **It never touches a finished photo.** Only names in the exact form that PictoPy gives to unfinished files are deleted.
- **It respects a second PictoPy.** Its folder is locked, so it is left alone.
- **The lock goes last.** Another PictoPy could otherwise take over the folder while it is being emptied, and lose what it puts there.
- **It can be cut off itself.** Whatever is left is deleted the next time.
- **A file that cannot be deleted yet** does not get in the way, because the next session has a folder of its own.

## The phone page

`upload.html` has no build step. It loads nothing from the internet, because the Wi-Fi may have no way there. The limits come from the backend when the page is rendered, so they exist only once.

- **Reconnecting.** A request that hears nothing for 15 seconds is given up. All files then wait for the same reconnection: ten tries, after 1, 2, 4, 8, 15 and then 30 seconds each. The count starts over when a request succeeds, when the phone is unlocked, when it is back online, and when somebody taps **Try again**.
- **Waiting for a slow computer.** Checking a long video can take minutes, during which `prepare` or `commit` stays quiet. The page then asks for the status in between, and keeps waiting as long as that is answered, up to 20 times. A piece may stay quiet twice, because on slow Wi-Fi its last part is still on its way after the browser has handed it over.
- **Staying in touch.** While files are sent, the page also asks for the status every two seconds. Checking a long video on the phone sends nothing for a while, and PictoPy would otherwise take the phone for lost. It is also how the phone hears that somebody clicked **Stop**.
- **One file cannot hold up the others.** If a request about a file fails ten times although the computer answers others, the file is marked as not sent and the rest continues.
- **Three files at a time.** The pieces of one file are sent one after the other.
- **When it is over, everything stops at once.** Pieces that are on their way are cut off, and nothing is checked any more. Only an answer about a file can still change its row, because PictoPy finishes a photo that it is saving.
- **After a reload** no code is needed, because the page keeps the phone's key in `localStorage`. The files have to be chosen again, because no browser lets a page keep them. PictoPy answers where each one stands, so what has arrived is not sent twice. If the browser doesn't let the page store anything, only the reload doesn't work.
- **Two tabs.** Scanning the QR code again opens the page a second time, with the same key. Each tab has a number in `sessionStorage`, which a reload keeps and other tabs don't see. So when one tab is done, PictoPy knows that another is still sending, and the session goes on. The first one says "Almost done" meanwhile. A tab that was closed is waited for only 10 seconds.
- **No cookies.** Over plain HTTP everyone on the Wi-Fi could read them. A browser also refuses one if it has a safer one with the same name from the same address, whatever the port, and does so without an error.
- **An old browser** that doesn't understand the script shows a hint after two seconds. The script removes the hint as soon as everything is set up.
- **Staying awake.** A page can only keep a phone from locking itself over HTTPS, so this one asks the person to do it.
- **The speed** is the average of the last five seconds, in megabits per second. The phone counts what it hands to the network and the computer what has arrived, so the two differ a little.

### Without HTTPS

A browser leaves out several features on a page without HTTPS. They are simply not there, so code that uses them fails only on a real phone and not on `localhost`. `test_receive_routes.py` checks that none of these is used:

| Missing | What the page does instead |
| --- | --- |
| `crypto.subtle` | `worker.js` hashes and encrypts with `noble.js`, in one worker for each file that is sent at the same time |
| `navigator.userAgentData` | It looks for `Android` and `Chrome/` in `navigator.userAgent`, which doesn't tell the model of a phone |
| `navigator.wakeLock` | It asks the person to keep the phone unlocked |

`noble.js` is a copy of ChaCha20-Poly1305 and SHA-256 from [`@noble/ciphers`](https://github.com/paulmillr/noble-ciphers) and [`@noble/hashes`](https://github.com/paulmillr/noble-hashes), two audited libraries without dependencies. To update it, change the versions here and in its header, and keep the header with the license:

```bash
npm install --no-save esbuild @noble/ciphers@2.5.0 @noble/hashes@2.5.1
echo 'export { chacha20poly1305 } from "@noble/ciphers/chacha.js";
export { sha256 } from "@noble/hashes/sha2.js";' |
  npx esbuild --bundle --format=iife --global-name=noble --target=es2020 --legal-comments=none
```

### What phones hand over

PictoPy saves exactly the bytes that the browser gives to the page, but some phones change a file before that. This is what we measured:

| Chosen from | File | Name | Date | Place |
| --- | --- | --- | --- | --- |
| iPhone, photo library | Unchanged, except that HEIC becomes JPEG | Kept | Kept | Kept |
| Android, file browser | Unchanged by Android 15 | Kept | Kept | Kept by Android 15, removed by Android 17 |
| Android, photo picker | Rewritten without the place | Replaced by a number | Only the one inside the photo | Removed |

The iPhone was the simulator with iOS 27.2, and Android the emulators of 15 and 17 with Chrome. An iPhone only sends HEIC when it is chosen from the Files app.

Three things in `upload.html` follow from this:

- **On Android the main button opens the file browser.** Chrome shows the photo picker when an input accepts images or videos, and the file browser when it accepts `application/octet-stream`. The photo picker is still there as a second button. Firefox would hide the photos with that type, so it only gets the ordinary button.
- **Files from the photo picker are kept open** with a stream until the end. Android makes temporary copies of them and replaces those when memory is short. Chrome then takes a file for changed and never reads it again.
- **HEIC is refused before sending**, because the library can't open it yet.

## Differences between systems

| | Windows | macOS | Linux |
| --- | --- | --- | --- |
| Lock on a session folder | `msvcrt.locking` | `fcntl.lockf` | `fcntl.lockf`. Not `flock`, which a helper process would keep |
| Moving without replacing | `os.rename` refuses a name that exists | A hard link, then the old name is deleted | The same |
| Forcing a file onto the disk | `os.fsync`, on a file that is open for writing | `F_FULLFSYNC`, because `fsync` stops at the memory of the drive | `os.fsync` |
| Using a port again right away | Left out, because it would allow taking over the port of another program | `SO_REUSEADDR` | `SO_REUSEADDR` |
| Time since the start, including sleep | `time.monotonic` | `CLOCK_MONOTONIC_RAW` | `CLOCK_BOOTTIME` |
| A connection that breaks while it is being accepted | asyncio then closes the port for good ([CPython #93821](https://github.com/python/cpython/issues/93821)). `receive_server_revive()` opens the same one again, because the phone knows no other. If it is taken, the session ends | Nothing happens | Nothing happens |
| Helper processes | | | Started as a copy of PictoPy, with its open socket. The socket is shut down and not only closed, or the port would stay open |
| Quitting PictoPy | The backend is ended at once, so the next start cleans up | The backend cleans up itself | The backend cleans up itself |
| Drives without hard links (USB sticks) | | It is checked that the name is free, then renamed, one file at a time | The same |

If port `52130` is busy, the next four are tried. The QR code always has the right one, but a firewall rule may not.

## Limits

| Limit | Value | Where |
| --- | --- | --- |
| Size of a file | 4 GB minus 1 byte, the most that a USB stick with FAT32 can hold | `RECEIVE_MAX_FILE_BYTES` in `app/config/settings.py` |
| Size of a piece | 8 MB | `RECEIVE_BLOCK_BYTES` in `app/config/settings.py` |
| Pieces held in memory at once | 4 | `_CHUNKS_AT_ONCE` in `app/receive/app.py` |
| Files in a session | 10,000 | `_MAX_FILES` in `app/receive/routes.py` |
| Space that always stays free | 1 GB | `_RESERVED_BYTES` in `app/receive/storage.py` |
| Tries for a damaged file | 3 | `_MAX_TRIES` in `app/receive/uploads.py` |
| Wrong codes | 5 | `_MAX_WRONG_CODES` in `app/receive/registry.py` |
| Other request bodies | 4 KB, and 512 KB for `prepare` | `_MAX_BODY_BYTES` and `_MAX_LIST_BYTES` in `app/receive/routes.py` |
| The head of a request | 16 KB | `h11`, which the listener uses for that reason. uvicorn's default, `httptools`, has no limit |
| Connections | 50, of which one device can have 20. Each is an open file, and macOS allows a program only 256 | `_MAX_CONNECTIONS` and `_MAX_PER_DEVICE` in `app/receive/server.py` |
| Types | What the library supports | `SUPPORTED_IMAGE_EXTENSIONS` and `SUPPORTED_VIDEO_EXTENSIONS` in `app/config/settings.py` |

## Receiving by hand

Start a session:

```bash
curl -X POST http://localhost:52123/receive/sessions
```

The answer has the `id` of the session, the `code`, and one link for each network interface. The first link is the best guess. Open it on a phone on the same Wi-Fi, enter the code and choose some photos. Then look at what the phone wants:

```bash
curl http://localhost:52123/receive/sessions/current
```

Accept it, and look again to follow the progress of every file:

```bash
curl -X POST http://localhost:52123/receive/sessions/<id>/accept
```

`POST …/decline` turns the phone away, and `DELETE /receive/sessions/<id>` stops the session at any time. The files that already arrived stay.

If the phone cannot open the link at all, the reasons are the same as for [album sharing](album-sharing.md#when-the-phone-cannot-connect): a firewall, two different networks, or a network that keeps its devices apart.

## Changing something

- **Another type of file:** add its extension to `SUPPORTED_IMAGE_EXTENSIONS` or `SUPPORTED_VIDEO_EXTENSIONS`, which the whole library shares. A photo also needs its format in `_PHOTO_FORMATS` in `app/receive/storage.py`, and a video format that does not start like MP4, MOV or WebM its first bytes in `receive_storage_is_media()`.
- **Another limit:** change the constant. The page gets the size of a piece, the size of a file and the number of files from the backend.
- **Another way to end:** add it to `ReceiveState`, and give the phone a text for it in `ENDINGS` in `upload.html`. Without one, the phone says that something went wrong. The desktop dialog needs a text as well.
- **Another reason for a failed file:** add it to `FailReason`, with a text in `REASONS` in `upload.html` and in the desktop dialog.
- **How files are written:** keep the order "check, force onto the disk, give it its name". `test_receive_recovery.py` fails if a crash in between can lose or damage a photo.
- **A new request for the phone:** put `Phone` or `Receiving` in its signature, which checks the ticket and whose it is, and read its body with `_read()`, which opens it. It has to be safe to repeat, so add it to `TestRepeats`.

## Running the tests

```bash
cd backend && pytest tests/test_receive_*.py
```

`tests/conftest.py` sends received files to a temporary folder in every test run, so no test can reach the pictures of the person who runs it.

| File | Covers |
| --- | --- |
| `test_receive_seal.py` | Sealing and tickets, what somebody who listens in gets to see, and the speed. The other files use its `Sealed` to send requests like the page |
| `test_receive_server.py` | The listener: busy ports, a port that got lost, browsers that try HTTPS first, connections that are silent, endless or too many, stopping with a silent phone or a helper process, and that the main backend keeps its signals and logging |
| `test_receive_registry.py` | The states and deadlines, a clock that is corrected, wrong codes, only one phone, phones that join at the same moment, two tabs |
| `test_receive_routes.py` | The page and its headers, pairing, limits of a request, and that every refusal looks the same |
| `test_receive_control.py` | The API for the desktop, and a whole visit over a real connection |
| `test_receive_upload.py` | Sending: pieces, drops, requests that come twice, two tabs, damaged files, limits, every way to end, and a whole transfer over a real connection |
| `test_receive_storage.py` | Names, moving without overwriting, flushing, free space, another drive |
| `test_receive_duplicates.py` | What counts as already here, and that only files of the same size are read |
| `test_receive_folder.py` | Where `PictoShare` is, and that received photos show up in a real library |
| `test_receive_cleanup.py` | Locks and leftovers, with other PictoPy processes that really crash |
| `test_receive_recovery.py` | A real process that is ended before every single disk operation of a transfer |

`test_receive_recovery.py` is the one to look at first when changing how files are saved. After every stop it starts PictoPy again, sends everything once more, and checks that nothing is damaged, left over or there twice.

## Known limitations

- **HEIC is refused** until the library can open it. iPhones convert it to JPEG when a photo is chosen from the photo library.
- **The phone may say "Not secure"** in its address bar, because browsers only know about HTTPS and not about the sealing.
- **An unfinished file starts over after PictoPy was restarted.** Within a session it continues where it stopped, but nothing unfinished is kept beyond that.
- **The page has to stay open.** A browser cannot send files in the background, and most phones stop it when they lock themselves, which the page cannot prevent. It continues when the phone is unlocked.
- **Only exact copies count as duplicates.** An edited or compressed photo is a new one.
- **Android removes details** before the page gets a file, see [What phones hand over](#what-phones-hand-over).
- **Photos over about 179 megapixels are refused**, because Pillow does not open them.
- **Others on the Wi-Fi can slow a transfer down**, like anything else on the network. They cannot stop PictoPy, and the phone continues when they stop.
- **IPv4 only**, like album sharing.
- **One phone at a time.**

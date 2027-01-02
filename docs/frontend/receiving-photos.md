# Receive Dialog

The Home page has a button **Receive from phone**. It opens a dialog that shows a QR code, asks whether a phone may send its files, and then shows the progress until everything has arrived.

This page is for developers. It covers the desktop side: how the dialog follows a session, what closing it does, and which details are easy to break. What the backend does, and the page that the phone opens, are described in [Python Backend Receiving Photos](../backend/backend_python/receiving-photos.md). The guide for users is [Receiving Photos from a Phone](../overview/receiving-photos.md).

## Overview

The backend does all the work and knows everything about a session. The dialog only asks for its state once a second and draws it. There is no copy in Redux that could get out of step.

```mermaid
flowchart LR
    Home["Home"] -- "isOpen, onClose" --> Dialog["ReceiveDialog"]
    Dialog --> Connect["ConnectPhone<br/>QR code, code, tips"]
    Dialog <-- "session, accept, stop…" --> Hook["useReceiveSession"]
    Hook <--> Cache[("React Query<br/>receive-session")]
    Hook -- "invalidates" --> Library[("React Query<br/>images, videos")]
    Cache <-- "once a second" --> Api["/receive/sessions"]
```

## Where the code lives

| File | Job |
| --- | --- |
| `pages/Home/Home.tsx` | The button, next to the title of the gallery or below the empty state, and the dialog |
| `components/Receive/ReceiveDialog.tsx` | One step at a time: title, content and buttons for every state, with the progress and the summary |
| `components/Receive/ConnectPhone.tsx` | The step with the QR code and the 4-digit code, including the help if the phone can't connect |
| `hooks/useReceiveSession.ts` | Starts, follows, answers and ends a session |
| `types/Receive.ts` | The session as the backend describes it. Mirrors `ReceiveSessionData` in `backend/app/routes/receive.py` |
| `api/api-functions/receive.ts` | One function for each request, with the addresses from `receiveEndpoints` in `api/apiEndpoints.ts` |

## The steps

`ReceiveDialog` shows exactly one step. The first of these that applies counts:

| When | Title | Content | Buttons |
| --- | --- | --- | --- |
| No session could be started | Could not start receiving | The reason | Try again |
| It is only just starting | Receive from phone | A spinner | |
| The backend doesn't answer | Lost the connection to PictoPy's backend | A spinner | |
| `waiting_for_phone` | Receive from phone | `ConnectPhone` | |
| `phone_connected` | iPhone is connected | What to do on the phone | Stop |
| `awaiting_accept` | iPhone wants to send 12 files | Their size | Decline, Accept |
| `receiving` | Receiving from iPhone | `ReceiveProgress` | Stop |
| `receiving` and `is_paused` | Paused, waiting for iPhone | `ReceiveProgress` | Stop |
| Any other state | From `ENDINGS` | `ReceiveSummary` | Close, Start again |

![Accepting files, and the progress](../assets/screenshots/receive-accept.png)
_The steps `awaiting_accept` and `receiving`_

- **Speed:** the backend measures it, and the dialog leaves it out below 0.1 Mbps, so it is gone when nothing arrives.
- **Progress:** a failed file counts with its full size, so the bar always reaches the end. Only files that are on their way are listed, and a phone sends three at a time.
- **Summary:** it counts what was received, what was already in PictoPy and what failed. Failed files are grouped by their reason, with the first three names of each, because a thousand photos often fail for the same one.
- **The last button** says **Receive more** instead of **Start again** after `completed`. Both do the same.

## Following a session

`useReceiveSession(isOpen)` is the only place that talks to the backend.

| It returns | Meaning |
| --- | --- |
| `session` | The latest state of the session, or `undefined` until there is one |
| `isStarting` | A new session is on its way |
| `startError` | Why no session could be started, ready to be shown |
| `isLost` | The backend doesn't answer, so `session` may be out of date |
| `isBusy` | A click on Accept, Decline or Stop is still on its way, so the buttons are disabled |
| `start`, `accept`, `decline`, `stop` | What the buttons do |

### Opening

```mermaid
flowchart TD
    Open["The dialog opens"] --> Known{"Is there a session<br/>in the cache?"}
    Known -- yes --> Show["Show it, and ask again<br/>every second while it's live"]
    Known -- no --> Create["POST /receive/sessions"]
    Create -- "a new session" --> Show
    Create -- "409: a phone is connected" --> Current["GET /receive/sessions/current"]
    Current --> Show
    Create -- "any other error" --> Error["Say why, and offer to try again"]
```

A `409` is not an error. It happens, for example, when the window was reloaded during a transfer, and then the dialog simply follows the session that is already there.

### Polling

The query with the key `['receive-session']` asks once a second as long as the session is live, and afterwards until every file has its result. It differs from others in four ways:

- **It goes on in the background** (`refetchIntervalInBackground`), because the person is looking at the phone and not at this window.
- **It never retries by itself.** The next question comes after a second anyway.
- **It is never forgotten** (`gcTime: Infinity`), or a long visit to another page would lose a running transfer.
- **An answer to a click cancels a poll** that is still under way. The poll would otherwise bring back the state from before the click.

Two problems look alike but mean different things:

| The backend | What the dialog shows |
| --- | --- |
| Doesn't answer | "Lost the connection", and it keeps asking. It goes on where it was once the backend is back |
| Answers `404`, although there was a session | "Receiving stopped". The backend was restarted, and that ends every session |

### Closing

**Closing the dialog ends the session, unless files are arriving.** A QR code that nobody sees any more must not let anyone in, but a transfer can take an hour, and nobody wants to look at a dialog for that long.

| The session | What closing does |
| --- | --- |
| Is only just starting | Waits for the answer, then ends it |
| Is just being accepted | Waits for the answer, then lets it go on |
| Waits for a phone, or for **Accept** | Ends it with `DELETE /receive/sessions/{id}`, and forgets it |
| Is receiving | Nothing. It goes on, and opening the dialog again shows how far it is |
| Is over | Forgets it, so the next opening starts a new one. A file that is still being saved [shows up in the gallery later](#the-gallery) |

Starting, answering and closing happen strictly one after the other (`steps`). If the dialog is closed and opened again quickly, a late reply could otherwise bring back the old session.

If the request to end it gets lost, the session ends by itself when its [time is up](../backend/backend_python/receiving-photos.md#time-limits).

### The gallery

PictoPy indexes received files in the background, about five a second, so they are not in the library yet when a session ends. If anything was saved, the hook invalidates the queries `images` and `videos` right away and again after 10, 30 and 90 seconds. That goes on after the dialog was closed, because then the person is looking at the gallery.

Copying a long video to another drive can take minutes. If the dialog is closed or **Start again** is clicked before that is done, the gallery is refreshed right away for the other files. After that, the hook keeps asking until the backend no longer names the session in `saving_sessions`, and then refreshes the gallery again. A new session may start in the meantime.

## The QR code

![The step with the QR code](../assets/screenshots/receive-qr-code.png)
_The step `waiting_for_phone`_

`ConnectPhone` gets the `id` of the session as its key, so every session starts afresh.

- **The QR code is always on white**, also in dark mode. Scanners need the light border.
- **More than one address:** the backend lists the addresses of all network interfaces, best guess first. If there are several, the person can choose another one below the QR code.
- **Another network:** the backend works out the addresses anew every time. If the chosen one is gone, the dialog switches to the best one and says that there is a new QR code to scan.
- **No network at all:** the dialog says so, and shows the QR code as soon as there is one.
- **Help after 20 seconds:** the usual reasons why a phone can't connect, with the port to open in a firewall, and a link to the guide for users. If no browser can be opened, the address of the guide is shown as text.

## Easy to break

- **Close stands where Decline was.** When someone double-clicks Decline, the second click lands in the next step. It must hit **Close** there and not **Start again**, which would show a new QR code right away.
- **Clicking next to the dialog doesn't close it.** After using the phone, people click on the window to get back to it, and that must not end the session.
- **The dialog must not change while it fades out.** Closing empties the session at once, and without `KeptWhileClosing` the spinner of the first step would flash up.
- **The dialog fades out faster than its background** (`data-[state=closed]:duration-100`). If the background were gone first, someone opening the dialog again in that moment would get the background in front of it, and nothing in it could be clicked.
- **The dialog is rendered outside of the gallery.** The Home page switches from the empty state to the gallery when the first photos arrive. If the dialog were part of either, it would disappear in the middle of a transfer.
- **The list of files keeps its height**, so the button below doesn't move away under the mouse.

## Changing something

- **Another way to end:** add it to `ReceiveState` in `types/Receive.ts`. TypeScript then reports that its title and hint are missing in `ENDINGS`.
- **Another reason for a failed file:** add it to `ReceiveFailReason`. TypeScript then reports the missing text in `REASONS`.

Both start in the backend, and the phone page needs a text as well, see [Changing something](../backend/backend_python/receiving-photos.md#changing-something) there.

### Trying it without a phone

Any browser on the same computer can take the place of the phone. Open the dialog, then get the link and the code with

```bash
curl http://localhost:52123/receive/sessions/current
```

Open the `url` and enter the `code`.

## Running the tests

```bash
cd frontend && npm test -- Receive Home
```

| File | Covers |
| --- | --- |
| `hooks/__tests__/useReceiveSession.test.tsx` | Following a session, answers that arrive late, closing in every state, a backend that is gone or was restarted, and refreshing the gallery |
| `components/Receive/__tests__/ReceiveDialog.test.tsx` | Every step from the QR code to the summary, the help, changing networks, and all endings and reasons |
| `pages/__tests__/Home.test.tsx` | The button, and that the dialog stays open when the first photos arrive |

They replace `@/api/api-functions` with mocks and use fake timers, so none of them needs a backend or has to wait.

## Related documentation

- [Receiving Photos from a Phone](../overview/receiving-photos.md) – The guide for users
- [Python Backend Receiving Photos](../backend/backend_python/receiving-photos.md) – Sessions, security, both APIs and how files are saved
- [State Management](state-management.md) – Why a session is not in Redux
- [UI Components](ui-components.md) – The other components

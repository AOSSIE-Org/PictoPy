# Receiving Photos from a Phone

Send photos and videos from your phone to PictoPy by scanning a QR code. It works on iPhone and Android, in the phone's own browser. There is no app to install and no account.

Everything goes straight from your phone to your computer over your own Wi-Fi. Nothing passes through the internet, and nothing is deleted from your phone.

```mermaid
flowchart LR
    P["📱 Your phone<br/>opens a page in its browser"] -- "encrypted" --> R{{"🛜 Your router"}}
    R --> C["💻 Your computer<br/>PictoPy checks and saves the photo"]
```

Three things are true of every transfer:

- **Nothing is saved before you agree.** Your computer shows whose phone it is and how much it wants to send, and waits for your click.
- **A ✓ means that a photo is safe.** It has been checked and is on your computer, even if the power goes out right afterwards.
- **It can be interrupted.** Lock your phone, lose the Wi-Fi or close your laptop: it continues, or you start again and only the rest is sent.

## Sending photos

Connect your phone and your computer to the same Wi-Fi. Then follow these four steps.

### 1. Show the QR code

On your computer, open the Home page of PictoPy and click **Receive from phone**.

![The QR code and the 4-digit code](../assets/screenshots/receive-qr-code.png)
_Your computer shows a QR code and a 4-digit code_

### 2. Open the page on your phone

Scan the QR code with the camera of your phone and open the link. Then type in the 4-digit code.

### 3. Choose your photos

Tap **Choose photos and videos**, select them, and tap **Send**. On Android, touch and hold the first one, then tap the others. Take your time: your computer waits for up to an hour.

![The page on the phone](../assets/screenshots/receive-phone.png)
_On your phone: entering the code, choosing photos and sending them_

### 4. Accept them on your computer

Check that it's your phone, and click **Accept**. Keep the page open and your phone unlocked until it says that everything is sent.

![Accepting files, and the progress](../assets/screenshots/receive-accept.png)
_Your computer asks first, and then shows the progress_

## While it is sending

- **You can close the window on your computer** once you have clicked **Accept**. Click **Receive from phone** again to see how far it is. PictoPy itself has to stay open, and your computer awake.
- **Both devices show the progress and the speed**, in megabits per second (Mbps). At 80 Mbps, 10 MB arrive every second. Your phone is usually a little ahead, because your computer only counts what has arrived.
- **Your phone must not lock itself.** If it does, sending pauses until you unlock it. For many or large files, choose a longer time in its display settings first.
- **To stop,** tap **Stop** on your phone or click it on your computer. Everything with a ✓ stays. If you want the rest later, start again and choose the same photos: those that arrived are skipped.

## Where the photos go

They are saved in a folder called `PictoShare` in your pictures folder, and appear in your library shortly after. If your pictures folder is part of OneDrive, iCloud, Dropbox, Google Drive or a similar service, `PictoShare` is in your home folder instead, so that your photos don't end up on the internet. PictoPy can't know about a backup program that you told to copy your pictures folder, and that one copies `PictoShare` too.

- **Nothing is overwritten.** If there is already an `IMG_1.jpg`, the new one becomes `IMG_1 (1).jpg`.
- **Nothing is there twice.** Photos that are already in your library or in `PictoShare` are skipped, so you can simply choose everything again.
- **Tags and faces** follow the AI Tagging switch of the folder, which is off at first. Turn it on in the settings.

## What comes along with a photo

PictoPy saves every file exactly as your phone hands it over. What a phone hands over differs:

| Phone | What you get |
| --- | --- |
| iPhone | The photo with its date and place. HEIC photos are converted to JPEG by the phone |
| Android, **Choose photos and videos** | The original with its name and date. Newer versions of Android remove the place |
| Android, **Use the photo picker** | The date the photo was taken, but not its name or place. 100 files at a time |

PictoPy accepts the same types of files as your library: JPEG, PNG, WebP, GIF, BMP and TIFF photos, and MP4, M4V, MOV and WebM videos. A single file can be up to 4 GB, and you can send up to 10,000 files at once.

!!! note "HEIC photos"
    PictoPy can't open HEIC photos yet, so it doesn't accept them. On an iPhone, choose them from the photo library and not from the Files app, and they arrive as JPEG. On Android, set the camera to save photos as JPEG.

## If something interrupts it

| What happens | What to do |
| --- | --- |
| The Wi-Fi drops, or the phone locks | Nothing. It continues where it stopped once your phone is back |
| The page says it can't reach your computer | Bring your phone back to the Wi-Fi and tap **Try again** |
| The page was reloaded or closed | Open the link again and choose the same photos. It continues without a new code |
| Nothing happens for 10 minutes, or for an hour while you choose photos | It ends. Start again and choose the same photos. Those that arrived are skipped |
| PictoPy or your computer stops | Everything with a ✓ is safe. Start again and choose the same photos |

Half-sent files never show up in your library. PictoPy deletes them by itself.

### What the messages mean

| On your phone | Why, and what to do |
| --- | --- |
| This link no longer works | It belongs to an earlier QR code, or another phone is already connected. Click **Receive from phone** on your computer and scan the QR code that it shows now |
| Too many wrong codes | After five wrong codes, the QR code and the code stop working. Click **Start again** on your computer to get new ones |
| Your computer stopped waiting | Nothing happened for ten minutes, or for an hour while you were choosing photos. Start again on your computer |
| Almost done | The last photo is being saved. If it stays, the page is open twice on your phone and the other one is still sending |
| Your computer is full | Free up some space there. PictoPy always leaves 1 GB free |
| More than your computer agreed to | You chose more photos after the page was reloaded. Send the others separately |
| Too many megapixels | PictoPy can't open photos of more than about 179 megapixels. Set the camera to a lower resolution, for example 50 instead of 200 megapixels |
| Damaged on the way | It arrived with errors three times in a row, which is rare. Send it again |
| Not sent | The connection broke again and again, or the transfer ended first. Choose it again the next time |

| On your computer | Why, and what to do |
| --- | --- |
| Paused, waiting for your phone | Your phone went quiet, because it is locked, shows another app or lost the Wi-Fi. Unlock it and open the page |
| Could not start receiving | The message says why. Usually PictoPy can't save files in the folder that it names |
| Lost the connection to PictoPy's backend | It keeps trying. If the message stays, restart PictoPy |

## When your phone can't connect

Work through these in order.

- **Check the Wi-Fi.** Both devices have to be in the same network. Turn off mobile data for a moment if your phone prefers it, and turn off any VPN on both devices.
- **Try another address.** If your computer has more than one, PictoPy lists them below the QR code. The first one is the best guess.
- **Let PictoPy through the firewall** of your computer, see [below](#the-firewall).
- **Try your phone's hotspot.** Guest and public Wi-Fi often keep devices apart, and nothing in PictoPy can change that. Turn on the hotspot of your phone and connect your computer to it. The photos go directly from one to the other, so sending them doesn't use up your mobile data.
- **Open the link in Safari or Chrome.** Some QR scanners open links inside their own app, where choosing photos may not work.

### The firewall

The part of PictoPy that receives photos is called `PictoPy_Server` there.

- **Windows** asks the first time. Allow both private and public networks. If you once clicked Cancel, open **Allow an app through Windows Firewall** and tick `PictoPy_Server` there.
- **macOS** asks the first time if its firewall is on. If you once clicked Deny, open **System Settings → Network → Firewall → Options** and allow `PictoPy_Server` there.
- **Linux** usually doesn't ask. Open TCP port 52130, or the one that PictoPy shows under "Can't connect?":

    ```bash
    # Ubuntu, Debian
    sudo ufw allow 52130/tcp

    # Fedora
    sudo firewall-cmd --add-port=52130/tcp
    ```

## Why your phone says "Not secure"

Your browser may show **Not secure** next to the address. It says that about every page without HTTPS, which needs an address on the internet, and your computer at home has none.

If a whole page warns you instead, your browser is set to do that for every page without HTTPS, also at home. In Chrome, the setting is called **Always use secure connections**. Tap **Continue to site**.

Your photos are encrypted all the same. The QR code holds a secret key that is new every time, and the page encrypts everything with it before it leaves your phone. Someone else on the Wi-Fi sees that something is sent, but not what.

## Who can send you something

- The QR code and the 4-digit code are new every time, and work for **one phone**. After five wrong codes, it's over.
- Nothing is saved before you click **Accept**. You see the name of the device, the number of files and their size first.
- Your computer only listens while you are receiving. Afterwards the link is dead.
- The phone can only send. It can't see your library or any other file.

One limit is worth knowing: on a network that you share with strangers, somebody with the right tools could pretend to be your computer. Your home Wi-Fi or your own hotspot is the better place for private photos, and nobody else should see the QR code.

## For developers

- [Python Backend Receiving Photos](../backend/backend_python/receiving-photos.md) describes sessions, security, both APIs and how files are saved.
- [Receive Dialog](../frontend/receiving-photos.md) describes the window on the computer.

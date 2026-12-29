# elsewhere
Free iPhone location changer for Mac and Windows that runs in your browser. Set any spot, or simulate walking, biking or driving from point A to B. More features coming soon.

![Elsewhere showing a driving route across Singapore](images/route.png)

## What you need

- A Mac or Windows PC, and an iPhone (iOS 17.4 or later)
- A USB cable (needed for first setup) and an internet connection
- Windows only: the **Apple Devices** app from the Microsoft Store (or iTunes), so the PC can see your iPhone

## Setup (once)

1. Install uv. Mac (with [Homebrew](https://brew.sh)): `brew install uv`. Windows: `winget install --id=astral-sh.uv -e`
2. On your iPhone, turn on Settings > Privacy & Security > Developer Mode.
3. On this GitHub page, click **Code > Download ZIP** and unzip it.

## Start

- **Mac:** double-click `start.command`. If macOS blocks it, go to System Settings > Privacy & Security and click **Open Anyway**.
- **Windows:** double-click `start.bat`. If Windows warns you, click **More info > Run anyway**.

Keep the window that opens running. The first start takes a few minutes. Windows support has not been tested yet.

## Use

The page opens in your browser. Plug in your iPhone, unlock it and tap Trust. The first time, open **iPhone setup** and press **Prepare iPhone**.

- **Search:** type a place and pick a result, or paste coordinates or a full Google Maps link.
- **Spot:** tap the map, then press **Move here**.
- **Route:** tap two or more points, pick a speed and press **Start route**.

Press **Back to real location** to stop faking. Quit from **iPhone setup > Quit Elsewhere**.

## Without a cable

1. With the cable plugged in, open **iPhone setup** and press **Turn on Wi-Fi**.
2. Put your computer and iPhone on the same Wi-Fi.
3. Unplug.

Wi-Fi can drop when the iPhone sleeps. Use the cable for long sessions.

Some apps and games ban accounts for fake locations.

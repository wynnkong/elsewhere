# elsewhere
Free iPhone location changer for Mac that runs in your browser. Set any spot, or simulate walking, biking or driving from point A to B. More features coming soon.

## What you need

A Mac, an iPhone (iOS 17.4 or later), a USB cable OR just an internet connection.

## Setup

Install uv with [Homebrew](https://brew.sh):

```
brew install uv
```

On your iPhone, turn on Settings > Privacy & Security > Developer Mode.

## Run

Download `LocationChanger.py`, then run this in the folder where you saved it:

```
uv run --python 3.13 LocationChanger.py
```

If the file is in your Downloads folder, just run this from anywhere:

```
uv run --python 3.13 ~/Downloads/LocationChanger.py
```

The app opens at http://localhost:8765. The first run takes a few minutes to install.

## Use

Plug in your iPhone, unlock it, tap Trust and press **Prepare iPhone**.

- **One spot:** tap the map, then press **Change location**.
- **Route:** turn on **Route mode**, tap two or more points, pick a speed and press **Start route**.
 
Press **Reset** to go back to your real location. Press Control+C in Terminal to quit.
 
Some apps and games ban accounts for fake locations.

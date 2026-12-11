# gnome-desktop-mcp

Computer use for Claude on Linux. An MCP server that lets Claude see and control a GNOME Wayland desktop, with its own cursor so you can keep using your mouse.

Not affiliated with Anthropic.

## What it does

- Presses buttons, flips switches and fills text fields through accessibility, so your mouse and keyboard stay free.
- Shows a second, orange cursor that glides to whatever is being pressed.
- Moves the Claude desktop window to the side while working, and puts it back afterwards.
- Takes screenshots of the whole screen or of a single window.
- Asks for screen permission once. You can revoke it at any time.

## Requirements

Tested on Ubuntu 26.04 with GNOME 50 on Wayland, with a single monitor.

```bash
sudo apt install python3-gi gstreamer1.0-pipewire gir1.2-atspi-2.0 gir1.2-gst-plugins-base-1.0 libnotify-bin
```

GNOME 50.1 has a compositor crash that remote control can trigger when a window closes under the pointer ([LP #2153399](https://bugs.launchpad.net/ubuntu/+source/mutter/+bug/2153399)). If your mutter doesn't have the fix yet, see [mutter-crash-fixes](https://github.com/sudsarkar13/mutter-crash-fixes).

## Install

```bash
git clone https://github.com/sudsarkar13/gnome-desktop-mcp.git
```

```bash
./gnome-desktop-mcp/install.sh
```

Then log out and back in once, so GNOME loads the cursor extension.

The installer registers the server with Claude Code. For another MCP client, run `/usr/bin/python3 ~/.local/share/claude-computer-use/server.py` as a stdio server.

## Use

Ask for something on your screen, such as "open Calculator and work out 128 times 47". The first time, GNOME asks you to share the screen.

To stop at any moment, use the stop button in the orange indicator on the top bar.

## Permission

After you allow it once, GNOME remembers the grant, and anything that runs this server can see and control your screen without asking again. The top bar still shows when it is in use.

To take the permission back, open **Revoke Computer Use Access** from the app grid, or run:

```bash
/usr/bin/python3 ~/.local/share/claude-computer-use/server.py --revoke
```

Screenshots are kept in memory only. The server refuses to list or press controls in Claude's own window and in GNOME's system dialogs, and tells the model never to type passwords. The mouse and keyboard tools can reach anything on screen, so treat the permission like handing someone your keyboard.

The extension also lets other programs in your session read the titles and positions of open windows.

## Limits

- Some controls only respond to a real click, such as check boxes and clickable list rows. For those the pointer is borrowed for a moment and then put back.
- Apps that don't expose their controls to accessibility, which includes many Electron apps and web pages, need the real mouse and keyboard.

## Uninstall

```bash
claude mcp remove --scope user linux-desktop
```

```bash
rm -r ~/.local/share/claude-computer-use ~/.local/share/gnome-shell/extensions/computer-use@local ~/.local/share/applications/computer-use-revoke.desktop
```

## License

MIT

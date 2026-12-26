# gnome-desktop-mcp

[![Release](https://img.shields.io/github/v/release/sudsarkar13/gnome-desktop-mcp)](https://github.com/sudsarkar13/gnome-desktop-mcp/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
![Ubuntu 26.04](https://img.shields.io/badge/Ubuntu-26.04-E95420?logo=ubuntu&logoColor=white)
![GNOME 50](https://img.shields.io/badge/GNOME-50-4A86CF?logo=gnome&logoColor=white)
![Wayland](https://img.shields.io/badge/display-Wayland-FFBC00?logo=wayland&logoColor=black)
![Python 3](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white)
[![M8ven Score](https://m8ven.ai/badge/mcp/sudsarkar13-gnome-desktop-mcp-damvvh?v=b82b5de34d8ca6aea4ad670a86c15e68)](https://m8ven.ai/mcp/sudsarkar13-gnome-desktop-mcp-damvvh?s=readme)

Computer use for Claude on Linux. An MCP server that lets Claude see and control a GNOME Wayland desktop, with its own cursor so you can keep using your mouse.

Not affiliated with Anthropic.

![Calculator being driven by the orange cursor, with the Claude window moved to the right](screenshots/working.png)

*This is what you see when the real mouse is in use: the owner's own desktop, which uses a customised Ubuntu theme. That is why there is an Apple icon in the top left corner. The Claude window stays visible to you, and its text is blurred here for privacy. It is never part of what Claude captures, as shown below. The picture is from an earlier version: other apps are now minimized, and the notice says that Esc stops it.*

## What it does

- Presses buttons, flips switches and fills text fields through accessibility, so your mouse and keyboard stay free.
- Works in windows behind yours, minimized or on another workspace, without bringing them forward.
- Asks once for all the apps a task needs, in the chat, and says which of them can run commands or reach all your files.
- Asks separately before it takes over the screen, which it only needs for things that can't be done in the background. It then waits until you stop using the mouse and keyboard, moves the Claude desktop window to the top right corner, minimizes other apps and works in front of you with an orange cursor. Everything goes back to its place afterwards.
- Has the same mouse and keyboard tools, with the same names, as the official [computer use tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool), including several actions in one call.
- Stops when you press Esc while it has your mouse.
- Shows an orange notice with a red recording dot, just above the chat input, so it is clear the screen is in use. It is attached to the chat window and moves with it.
- Never captures that window or the notice. A whole-screen screenshot shows the wallpaper and allowed apps that lie under them, and a window screenshot shows the whole window even where the chat window covers it. The chat window is also left out of window lists, so only the app being worked on is seen.
- Takes screenshots of a whole monitor or of a single window, and enlarges parts of them.
- Presses the buttons of web pages and Electron apps, if it opened the browser or app itself.
- Leaves apps you haven't allowed out of screenshots. You can settle the questions about an app for good by saying so in the chat.
- Asks for screen permission once. You can revoke it at any time.

## Requirements

Tested on Ubuntu 26.04 with GNOME 50 on Wayland.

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

## Use with Claude

Claude's built-in computer use isn't available on Linux. This server fills that gap by giving Claude the same kind of tools through [MCP](https://modelcontextprotocol.io).

### Claude Code

The installer registers the server for you. To do it by hand:

```bash
claude mcp add --scope user linux-desktop -- /usr/bin/python3 ~/.local/share/claude-computer-use/server.py
```

Start a new session and run `/mcp` to check that `linux-desktop` is connected.

### Claude desktop app

The **Code** tab uses the same settings as Claude Code, so there is nothing more to set up. Start a new session after installing.

For regular chats, add this to `~/.config/Claude/claude_desktop_config.json`, with your own user name in the path, then restart the app. This route hasn't been tested yet.

```json
{
  "mcpServers": {
    "linux-desktop": {
      "command": "/usr/bin/python3",
      "args": ["/home/you/.local/share/claude-computer-use/server.py"]
    }
  }
}
```

### Other MCP clients

Run `/usr/bin/python3 ~/.local/share/claude-computer-use/server.py` as a stdio server.

## Use

Ask for something on your screen, such as "open Calculator and work out 128 times 47". The first time, GNOME asks you to share the screen.

To stop at any moment, use the stop button in the orange indicator on the top bar. While your mouse and keyboard are in use, pressing Esc does the same. Stopping the answer in the chat ends what is running, but keeps the session.

## How it works

1. You are asked for the apps the task needs. Once you allow them, the session starts. Nothing moves, and you keep working.

2. It opens the app behind your windows and presses controls through accessibility.

3. If a step needs a real click or real typing, you are asked whether it may take over the screen. Then the chat window moves to the top right corner, other apps are minimized and the app comes to the front, as in the picture at the top. You can watch it work.

4. It takes a screenshot to check the result, then ends the session and puts everything back. A screenshot of an app is the whole app window, with nothing of the Claude window in it, even where that window sits on top.

   ![What Claude gets: only the Calculator window, showing the result 6016](screenshots/what-claude-sees.png)

## Tools

| Tool | What it does | Uses your mouse or keyboard |
| --- | --- | --- |
| `request_access` | Asks you for the apps a task needs and starts | No |
| `request_full_control` | Asks you for the mouse and keyboard | No |
| `open_application` | Opens an installed app by name | No |
| `list_windows` | Lists open windows | No |
| `screenshot` | Captures a monitor or one window | No |
| `zoom` | Enlarges a part of the last screenshot | No |
| `list_elements` | Lists an app's buttons, switches and fields | No |
| `press` | Presses one of those controls | No |
| `set_text` | Replaces the text in a field | No |
| `left_click` | Clicks a point on screen | Yes |
| `double_click` | Clicks twice | Yes |
| `triple_click` | Clicks three times | Yes |
| `right_click` | Clicks the right button | Yes |
| `middle_click` | Clicks the middle button | Yes |
| `left_click_drag` | Drags from one point to another | Yes |
| `mouse_move` | Moves the pointer | Yes |
| `left_mouse_down` | Holds the left button | Yes |
| `left_mouse_up` | Lets go of it | Yes |
| `cursor_position` | Tells where the pointer is | No |
| `scroll` | Scrolls at a point | Yes |
| `type` | Types into the focused window | Yes |
| `key` | Presses a key or shortcut | Yes |
| `hold_key` | Holds a key or shortcut for some seconds | Yes |
| `wait` | Waits some seconds | No |
| `computer_batch` | Runs several of these in one call | Depends on the actions |
| `set_permission` | Remembers whether to ask about an app or the mouse | No |
| `stop_session` | Stops sharing | No |

## Permission

After you allow it once, GNOME remembers the grant, and anything that runs this server can see and control your screen without asking again. The top bar still shows when it is in use.

To take the permission back, open **Revoke Computer Use Access** from the app grid, or run:

```bash
/usr/bin/python3 ~/.local/share/claude-computer-use/server.py --revoke
```

Apart from that, you are asked about the apps a task needs, all in one question. It appears in the chat if your client supports [MCP elicitation](https://modelcontextprotocol.io/specification/2025-06-18/client/elicitation), and as a notification if not. The client decides what the buttons are called: **Submit** or **Accept** allows, **Decline** refuses. Your answer counts until the chat ends or you stop the session. Until you allow an app:

- its windows and menus are left out of whole-screen screenshots, and their titles out of the window list
- its controls can't be listed or pressed
- clicks and typing don't reach it

You can settle this for every chat by saying so, for example:

- "always allow Files" or "always allow my mouse"
- "never use my mail app"
- "stop asking me about anything"
- "ask me again"

Allowing something for good by saying so asks you one last time, so that text on a web page can't do it in your name. Think twice about allowing everything: it includes browsers where you are signed in, your files and system settings. The choices are kept in `permissions.json` next to the server, and revoking the permission forgets them.

The chat window, GNOME's panels, notifications and system prompts are always off limits. Terminals and code editors can be clicked with the left button but not typed in, because typing there runs commands. An allowed app can still do whatever that app can do, so think about browsers where you are signed in.

Screenshots are kept in memory only. Only one chat can use the desktop at a time, and the extension only answers the server that GNOME is sharing the screen with.

## Limits

- Some controls only respond to a real click, such as check boxes and clickable list rows. For those it has to take over the screen.
- Browsers and Electron apps only expose their controls to accessibility when `open_application` starts them. If one is already running, it needs the real mouse and keyboard, or to be closed and opened again. Text fields in them always need real typing.
- Other monitors can only be used if you chose them in GNOME's sharing dialog. To choose again, revoke the permission first.
- Several monitors were only tested in a headless session, not on real hardware.

## Uninstall

```bash
claude mcp remove --scope user linux-desktop
```

```bash
rm -r ~/.local/share/claude-computer-use ~/.local/share/gnome-shell/extensions/computer-use@local ~/.local/share/applications/computer-use-revoke.desktop
```

## Tests

```bash
python3 -m unittest
```

They run in a few seconds and don't touch your desktop or your saved permission. `pytest` works too.

A second set runs the real server and extension in a separate, headless GNOME session. It takes about five minutes and doesn't touch your desktop either:

```bash
integration/session.sh python3 -m unittest discover -s integration
```

For the tests with two monitors:

```bash
TEST_MONITORS="1280x800 1024x768" integration/session.sh python3 -m unittest discover -s integration -p test_apps.py
```

## License

MIT

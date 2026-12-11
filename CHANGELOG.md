# Changelog

## 0.4.0 - 2026-12-12

- Whole-screen screenshots no longer show a grey block where the chat window and the notice are. They show the wallpaper and any windows that lie under them, as if the chat window were not there. Your own screen does not flicker.
- The extension only hands out screen pictures while a session is running.
- To update, run `./install.sh` and log out and back in.

## 0.3.1 - 2026-12-12

- The README pictures are now of a real desktop, with a picture of what Claude gets from a screenshot: only the app window, focused, without the Claude window.

## 0.3.0 - 2026-12-12

- The chat window now shrinks to a bit over half the screen height in the top right corner while working.
- A glowing orange notice with a red recording dot shows above the chat input, centred on the chat window, while the screen is in use. It belongs to the chat window: it moves with it and goes under any window raised over it.
- The chat window and the notice are blanked out of whole-screen screenshots, where they are visible, and left out of the window list.
- A screenshot of a single window shows that window in full, even where the chat window covers it.
- A screenshot of a single window brings that window to the front and focuses it, so it is drawn as the active window.
- The chat window is placed correctly after it is un-maximized, instead of being left centred.

## 0.2.0 - 2026-12-11

First release.

- Control a GNOME Wayland desktop from any MCP client.
- Press buttons, flip switches and fill text fields without using your mouse or keyboard.
- A separate orange cursor shows what is being pressed.
- The chat app window moves aside while working and is restored afterwards.
- Screenshots of the whole screen or a single window.
- Screen permission is asked once and can be revoked at any time.

Tested on Ubuntu 26.04 with GNOME 50 on Wayland, with a single monitor.

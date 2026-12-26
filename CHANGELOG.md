# Changelog

## 0.12.0 - 2026-12-26

- Stopping Claude in the chat now also stops what is running, such as a long wait, typing or the rest of a batch. Before, it went on to the end.
- "Never use" and "ask me again" now count for controls that were listed before you said so. They could still be pressed.
- After you stop a session, all apps need a new yes. Before, you were asked about one and those you had allowed earlier came back with it.
- An app's controls can be listed by the name in the window list. Files, for example, was not found by its name.
- The window list tells Claude when you did not allow an app, instead of saying you had not been asked yet.
- The simulated user in the tests no longer presses Share before everything in the sharing dialog is switched on.

## 0.11.0 - 2026-12-26

- When an app turns out to be needed later, the question now says what for. If another app opened the window, such as a file chooser, it names that app.
- Claude is told when you have just allowed an app during a step.

## 0.10.0 - 2026-12-26

Permission

- You are asked once for all the apps a task needs, with a note about those that can run commands or reach all your files. The new tool `request_access` replaces `start_session`.
- Taking over the screen is a question of its own, with the new tool `request_full_control`. Until you agree, everything stays in the background: a click no longer brings up that question by itself.
- Questions now appear in the chat instead of as a notification, and wait there until you answer. It needs a client that supports MCP elicitation. Others still get the notification.
- Right clicks, middle clicks, drags and clicks with a key held are refused in terminals and code editors, because they can paste into them.

Tools

- The mouse and keyboard tools now have the names and arguments of the official computer use tool. `click`, `move_mouse`, `drag`, `type_text`, `press_key` and `open_app` became `left_click`, `mouse_move`, `left_click_drag`, `type`, `key` and `open_application`, and `zoom` takes a `region`.
- New: `double_click`, `triple_click`, `right_click`, `middle_click`, `left_mouse_down`, `left_mouse_up`, `cursor_position`, `hold_key` and `wait`. Clicks and scrolling can hold shift, ctrl or alt, and `key` can repeat.
- New: `computer_batch` runs several actions in one call and stops at the first that fails.
- The preview card in the chat is gone. Screenshots are part of the chat anyway.
- The pointer goes back to where you had it when the session ends, not after every click.

Fixes

- A file chooser or system prompt that another program shows for an allowed app no longer counts as that app. It could be seen and clicked without asking.
- An app that runs without a window, such as one that waits in the background, is no longer asked about. There was nothing to use in it, and the question came under a name that saved permissions don't know.
- Asking for an app by name no longer picks another app whose window title mentions it, such as an editor with a project of that name.
- When no installed app has the name you used, such as "VS Code" for Visual Studio Code, Claude is told what the installed apps are called. So "always allow VS Code" now finds the right one.
- More tests on windows returning to their place: maximized, fullscreen and on a second monitor.

## 0.9.0 - 2026-12-25

- The preview has moved from the bottom left of the screen into the chat, as a card that shows the last picture of the app and where the cursor is. It needs a client that supports MCP Apps.
- A session no longer slows the computer down while nothing happens. The screen is not recorded all the time any more, and the notice no longer pulses, which made GNOME redraw the screen constantly.
- You can settle permissions for every chat by saying so, such as "always allow Files", "never use my mail app", "stop asking me" or "ask me again". The new tool `set_permission` remembers it. Allowing something for good is confirmed once on your screen. Terminals and code editors still can't be typed in, and Esc still stops everything.

## 0.8.0 - 2026-12-25

More apps

- Browsers and Electron apps, such as Chrome and VS Code, now offer their buttons when `open_app` starts them, including those of the web page. Text fields still need real typing. This only affects apps started that way and changes no settings. An app that is already running has to be closed first.
- `list_elements` can be narrowed down with `containing`, for pages with many controls.
- New tool `zoom` enlarges a part of the last screenshot, for small text on large screens.
- Several monitors: choose which ones to share in GNOME's dialog, and pass `monitor` to `screenshot`. Clicks work on each of them. If you allowed a single screen before, that stays so until you revoke the permission and choose again.

Fixes

- Clicks land in the right place when the shared monitor is not the leftmost one.
- Apps started by `open_app` can no longer disturb the connection by printing messages.
- An app that is slow to start or asks for the keyboard several times, as Chrome does, no longer gets it while you are working in another window. If you changed windows in the meantime, the keyboard stays with the one you are in now.
- Without a chat window, for example when working from a terminal, the notice is shown at the top of the screen instead of in the middle.

## 0.7.0 - 2026-12-25

Using your mouse and keyboard

- You are asked before your real mouse or keyboard is used for the first time in a chat. If you say no, everything that works in the background still does.
- Windows of apps you haven't allowed are minimized during that time. Afterwards every window goes back to where it was, in the same order and with the same one in use.
- Press Esc to stop at any moment. The notice in the chat window says so. After that, a new session and the mouse both need a new yes.

Tools

- Every tool now says whether it only reads, can change or delete something, can be repeated safely, and reaches beyond the desktop (`readOnlyHint`, `destructiveHint`, `idempotentHint` and `openWorldHint`), so apps can warn you before it runs.

## 0.6.0 - 2026-12-25

Working in the background

- Apps are no longer brought to the front to be used. Pressing controls, filling fields and window screenshots work while the app is behind your windows, minimized or on another workspace, and your window keeps the keyboard.
- A small live preview at the bottom left shows the app being used, with the orange cursor moving inside it. It goes away when you switch to that app yourself.
- Windows that open along the way stay behind yours.
- The chat window only moves aside when your real mouse or keyboard is needed, and those wait until you have stopped typing or moving the mouse for a second.
- After a window screenshot, a click only lands in that window, even if it was moved in the meantime.

Safety

- Whole-screen screenshots only contain the top bar and windows of apps you allowed. Before, the overview, notifications and menus of other apps could show in them.

## 0.5.0 - 2026-12-25

Safety

- You are asked before an app is used for the first time in a chat, with a notification. Windows of other apps are left out of screenshots, and their titles out of the window list.
- Clicks no longer land on the chat window or on anything else that a screenshot leaves out. The app is brought forward first, or the click is refused. GNOME's panels, notifications and prompts can't be clicked.
- Typing only goes to an app you allowed. Terminals and code editors can be clicked but not typed in, because typing there runs commands. System shortcuts such as Super and Alt+F2 are refused.
- The extension only answers the server, and only while GNOME is sharing the screen with it. Before, any program in your session could ask it for pictures of your windows.
- Only one chat can use the desktop at a time.
- If you stop a session from the top bar, the chat has to ask before starting another.

Fixes

- GNOME no longer crashes when the chat window is closed while it is moving aside or back.
- Starting a session works with animations turned off, and from the overview.
- The first character typed in a session is no longer lost.

Tests

- New tests run the real server and extension in a separate headless GNOME session.

To update, run `./install.sh`, then log out and back in. The server now needs the extension of the same version.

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

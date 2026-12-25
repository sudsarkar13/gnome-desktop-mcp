import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Mtk from 'gi://Mtk';
import Shell from 'gi://Shell';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const IFACE = `
<node>
  <interface name="local.ComputerUse">
    <method name="Version">
      <arg type="s" direction="out"/>
    </method>
    <method name="Begin"/>
    <method name="End"/>
    <method name="Windows">
      <arg type="s" direction="out"/>
    </method>
    <method name="Allow">
      <arg type="s" direction="in" name="apps"/>
    </method>
    <method name="At">
      <arg type="d" direction="in" name="x"/>
      <arg type="d" direction="in" name="y"/>
      <arg type="s" direction="out"/>
    </method>
    <method name="Focus">
      <arg type="s" direction="out"/>
    </method>
    <method name="Watch">
      <arg type="u" direction="in" name="id"/>
    </method>
    <method name="KeepFocus"/>
    <method name="TakeOver"/>
    <method name="EscapeStops">
      <arg type="b" direction="in" name="on"/>
    </method>
    <method name="Raise">
      <arg type="u" direction="in" name="id"/>
    </method>
    <method name="Pointer">
      <arg type="d" direction="out" name="x"/>
      <arg type="d" direction="out" name="y"/>
    </method>
    <method name="Masked">
      <arg type="s" direction="out"/>
    </method>
    <method name="Capture">
      <arg type="u" direction="in" name="id"/>
      <arg type="s" direction="out" name="path"/>
    </method>
    <method name="Screen">
      <arg type="i" direction="in" name="x"/>
      <arg type="i" direction="in" name="y"/>
      <arg type="s" direction="out" name="screen"/>
      <arg type="s" direction="out" name="wallpaper"/>
    </method>
    <method name="Point">
      <arg type="u" direction="in" name="id"/>
      <arg type="d" direction="in" name="x"/>
      <arg type="d" direction="in" name="y"/>
      <arg type="b" direction="in" name="pressed"/>
    </method>
  </interface>
</node>`;

// stands for everything GNOME Shell draws itself
const SHELL = {app: 'gnome-shell', name: 'GNOME'};
const COMPACT_WIDTH = 440;
const COMPACT_HEIGHT = 0.6; // of the screen height
const MARGIN = 12;
// the notice sits just above the chat input at the bottom of the window
const INPUT_HEIGHT = 130;
const NOTICE_GAP = 12;
const NOTICE_TEXT = 'Claude is using your screen';
const CONTROL_TEXT = 'Claude has your mouse. Press Esc to stop.';
// padding around areas that are blanked out of screenshots
const WINDOW_PAD = 6;
const GLOW_PAD = 30;
// the card that shows an app Claude is using behind your windows
const CARD_WIDTH = 320;
const CARD_HEIGHT = 220;
const CARD_CURSOR = 22;
// how long after an action a window that opens can be Claude's doing, and how long
// it and the app being used are kept from taking the keyboard once they try
const OPENING_US = 15000000;
const KEEP_FOCUS_US = 3000000;
const GLIDE_MS = 400;
// tip of the arrow inside cursor.svg
const HOTSPOT_X = 5;
const HOTSPOT_Y = 4;

export default class ComputerUseExtension extends Extension {
    enable() {
        this._buildNotice();
        this._buildCard();
        this._cursor = new St.Icon({
            gicon: Gio.icon_new_for_string(`${this.path}/cursor.svg`),
            icon_size: 36,
            visible: false,
        });
        Main.uiGroup.add_child(this._cursor);

        this._claude = null;
        this._saved = null;
        this._claudeRect = null;
        this._followed = null;
        this._shown = 0;
        this._signals = [];
        this._takenOver = false;
        this._putAway = null;
        this._escape = 0;
        this._watched = null;
        this._keep = null;
        this._watch = 0;
        this._owner = null;
        this._allowed = [];
        this._closing = new WeakSet();
        this._followSharing();
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE, this._guarded());
        this._dbus.export(Gio.DBus.session, '/local/ComputerUse');
    }

    disable() {
        this.End();
        this._unfollowSharing();
        if (this._timer)
            GLib.source_remove(this._timer);
        this._timer = 0;
        this._dbus.unexport();
        this._dbus = null;
        this._cursor.destroy();
        this._cursor = null;
        this._notice.destroy();
        this._notice = null;
        this._card.destroy();
        this._card = null;
    }

    // Everything here shows or moves things on your desktop, so it is only for the
    // program that began a session, and a session can only begin while GNOME has
    // granted one. Without this any program could read your windows from here.
    _guarded() {
        const {methods} = Gio.DBusNodeInfo.new_for_xml(IFACE).interfaces[0];
        const refuse = (invocation, reason) => invocation.return_error_literal(
            Gio.DBusError, Gio.DBusError.ACCESS_DENIED, reason);
        return Object.fromEntries(methods.map(({name, out_args}) => [`${name}Async`, (params, invocation) => {
            const sender = invocation.get_sender();
            if (name === 'Begin' && !this._sharing.size) {
                refuse(invocation, 'The desktop is not being shared.');
            } else if (name === 'Begin' ? this._owner && this._owner !== sender
                : name !== 'Version' && this._owner !== sender) {
                refuse(invocation, 'This session belongs to another program.');
            } else if (this[`${name}Async`]) {
                this[`${name}Async`](params, invocation);
            } else {
                const result = this[name](...params);
                const signature = out_args.map(arg => arg.signature).join('');
                const values = out_args.length === 1 ? [result] : result;
                invocation.return_value(signature ? new GLib.Variant(`(${signature})`, values) : null);
            }
        }]));
    }

    // Keeps track of the remote control sessions GNOME has granted.
    _followSharing() {
        this._sharing = new Map();
        this._controller = global.backend.get_remote_access_controller();
        this._newHandle = this._controller?.connect('new-handle', (_controller, handle) => {
            if (handle.is_recording)
                return;
            this._sharing.set(handle, handle.connect('stopped', () => {
                this._sharing.delete(handle);
                if (!this._sharing.size)
                    this.End();
            }));
        });
    }

    _unfollowSharing() {
        this._sharing.forEach((id, handle) => handle.disconnect(id));
        this._sharing.clear();
        if (this._newHandle)
            this._controller.disconnect(this._newHandle);
        this._newHandle = 0;
        this._controller = null;
    }

    Version() {
        return this.metadata['version-name'];
    }

    BeginAsync(_params, invocation) {
        this._unwatch();
        this._owner = invocation.get_sender();
        // tidy up if the caller exits without calling End
        this._watch = Gio.bus_watch_name(Gio.BusType.SESSION, this._owner,
            Gio.BusNameWatcherFlags.NONE, null, () => this.End());
        const {display} = global;
        this._signals = [
            display.connect('restacked', () => this._placeNotice()),
            display.connect('window-created', (_display, window) => {
                if (this._keep && GLib.get_monotonic_time() < this._keep.since + OPENING_US)
                    this._keep.opened.set(window, null);
            }),
            display.connect('notify::focus-window', () => {
                this._giveFocusBack();
                this._placeCard();
            }),
            display.connect('accelerator-activated', (_display, action) => {
                if (action === this._escape)
                    this._sharing.forEach((_id, handle) => handle.stop());
            }),
        ];
        this._followClaude();
        this._showNotice();
        invocation.return_value(null);
    }

    // From here on your mouse and keyboard are used, so everything else makes room.
    TakeOver() {
        if (this._takenOver)
            return;
        this._takenOver = true;
        this._keep = null;
        this._showInCard(null);
        Main.overview.hide();
        this._putWindowsAway();
        this._compactClaude();
        this._showCursor();
        this._noticeText.text = CONTROL_TEXT;
        this._placeNotice();
        this.EscapeStops(true);
    }

    // Esc ends the session while your mouse and keyboard are used. It is let through
    // for the moments the app itself needs an Esc.
    EscapeStops(on) {
        if (this._escape)
            global.display.ungrab_accelerator(this._escape);
        this._escape = 0;
        if (!on || !this._takenOver)
            return;
        const {display} = global;
        this._escape = display.grab_accelerator('Escape', Meta.KeyBindingFlags.NONE);
        if (this._escape) {
            Main.wm.allowKeybinding(Meta.external_binding_name_for_action(this._escape),
                Shell.ActionMode.ALL);
        }
    }

    End() {
        this._unwatch();
        this._owner = null;
        this._allowed = [];
        this._signals.forEach(id => global.display.disconnect(id));
        this._signals = [];
        this._takenOver = false;
        this.EscapeStops(false);
        this._keep = null;
        this._showInCard(null);
        this._cursor.hide();
        this._hideNotice();
        this._restoreClaude();
        this._bringWindowsBack();
        this._unfollowClaude();
    }

    // Shows this window in the card while it is behind others.
    Watch(id) {
        if (!this._takenOver)
            this._showInCard(this._windows().find(w => w.get_stable_sequence() === id) ?? null);
    }

    // The app being used and windows that open because of it must not take the keyboard
    // from you in the next moments.
    KeepFocus() {
        if (this._takenOver)
            return;
        this._keep = {
            window: global.display.focus_window,
            since: GLib.get_monotonic_time(),
            opened: new Map(this._keep?.opened),
        };
    }

    Windows() {
        return JSON.stringify(this._windows().map(window => {
            const {x, y, width, height} = window.get_frame_rect();
            return {
                id: window.get_stable_sequence(),
                pid: window.get_pid(),
                ...this._app(window),
                title: window.get_title(),
                showing: window.showing_on_its_workspace() && window.located_on_workspace(
                    global.workspace_manager.get_active_workspace()),
                x, y, width, height,
            };
        }));
    }

    // The apps you allowed. Whole-screen pictures leave out windows of any other.
    Allow(apps) {
        this._allowed = JSON.parse(apps);
    }

    // What a click at this point would reach. Anything that isn't a window belongs
    // to GNOME itself: the panels, notifications and dialogs.
    At(x, y) {
        const window = this._windowAt(x, y);
        return JSON.stringify(window ? {id: window.get_stable_sequence(), ...this._app(window)} : SHELL);
    }

    _windowAt(x, y) {
        let actor = global.stage.get_actor_at_pos(Clutter.PickMode.REACTIVE, x, y);
        while (actor && !(actor instanceof Meta.WindowActor))
            actor = actor.get_parent();
        return actor?.meta_window;
    }

    // What typing would reach.
    Focus() {
        const window = Main.modalCount ? null : global.display.focus_window;
        return JSON.stringify(window ? this._app(window) : SHELL);
    }

    Raise(id) {
        const window = this._windows().find(w => w.get_stable_sequence() === id);
        if (!window)
            return;
        // raises and focuses, so the app is drawn as the active window
        Main.activateWindow(window);
    }

    _app(window) {
        const app = Shell.WindowTracker.get_default().get_window_app(window);
        const name = window.get_wm_class() ?? '';
        if (!app || app.is_window_backed()) {
            const installed = Shell.AppSystem.get_default().lookup_app(`${name}.desktop`);
            return {app: name, name: installed?.get_name() ?? name};
        }
        return {app: app.get_id().replace(/\.desktop$/, ''), name: app.get_name()};
    }

    _isClaude(window) {
        return /claude/i.test(window.get_wm_class() ?? '');
    }

    _isPrivate(window) {
        return this._isClaude(window) || !this._allowed.includes(this._app(window).app);
    }

    // If the screen can't be drawn that way, these areas are blanked out of a picture
    // of it instead, as [x, y, width, height].
    // Only the parts of private windows and the notice that are really visible: where
    // another window covers them there is nothing to hide, and that window is kept.
    Masked() {
        if (Main.overview.visible || Main.modalCount || Main.messageTray._banner)
            return JSON.stringify([[0, 0, global.screen_width, global.screen_height]]);
        const windows = this._windows();
        const above = window => windows.slice(windows.indexOf(window) + 1)
            .filter(w => !w.minimized).map(w => w.get_frame_rect());
        const areas = [];
        for (const window of windows) {
            const actor = window.get_compositor_private();
            if (!this._isPrivate(window) || window.minimized || !actor)
                continue;
            const [x, y] = actor.get_transformed_position();
            const [width, height] = actor.get_transformed_size();
            areas.push(...this._visible(this._padded(x, y, width, height, WINDOW_PAD), above(window)));
        }
        if (this._noticeShown && this._notice.visible) {
            const {x, y, width, height} = this._noticeRect();
            const holes = this._claude ? above(this._claude) : [];
            areas.push(...this._visible(this._padded(x, y, width, height, GLOW_PAD), holes));
        }
        if (this._card.visible)
            areas.push(this._padded(this._card.x, this._card.y, this._card.width, this._card.height, WINDOW_PAD));
        return JSON.stringify(areas);
    }

    // The window's own picture as a PNG file, even where other windows cover it.
    // The caller reads the file and deletes it.
    Capture(id) {
        const window = this._windows().find(w => w.get_stable_sequence() === id);
        const actor = window?.get_compositor_private();
        if (!actor || this._isPrivate(window))
            return '';
        const frame = window.get_frame_rect();
        const buffer = window.get_buffer_rect();
        const surface = actor.get_image(new Mtk.Rectangle({
            x: frame.x - buffer.x,
            y: frame.y - buffer.y,
            width: frame.width,
            height: frame.height,
        }));
        const path = this._picturePath();
        surface.writeToPNG(path);
        surface.finish();
        return path;
    }

    // The monitor at this position as a PNG file, drawn with only the top bar and the apps you
    // allowed. The chat window, other apps, notifications, menus and the overview are
    // switched off for that one draw, so what lies under them shows instead.
    // The draw finishes before anything is shown again, so you never see a flicker.
    // GNOME does not draw the wallpaper under an opaque window, so a hidden one
    // leaves a transparent gap. The wallpaper comes as a second file, drawn on its
    // own, for the caller to put under the first. Both files are for the caller to
    // read and delete.
    ScreenAsync([x, y], invocation) {
        const reply = (screen, wallpaper) =>
            invocation.return_value(new GLib.Variant('(ss)', [screen, wallpaper]));
        const monitor = Main.layoutManager.monitors.find(m => m.x === x && m.y === y);
        if (!monitor) {
            reply('', '');
            return;
        }
        const rect = new Mtk.Rectangle({
            x: monitor.x,
            y: monitor.y,
            width: monitor.width,
            height: monitor.height,
        });
        const scale = monitor.geometry_scale;
        const draw = () => global.stage.paint_to_content(rect, scale,
            global.stage.get_color_state(), Clutter.PaintFlag.NO_CURSORS);

        const {window_group: windows, top_window_group: popups} = global;
        const hidden = global.get_window_actors().filter(actor => this._isPrivate(actor.meta_window));
        hidden.push(this._notice);
        const shown = hidden.map(actor => actor.visible);
        // made transparent, because hiding a menu or dialog would close it
        const above = Main.uiGroup.get_children()
            .filter(actor => ![windows, popups, Main.layoutManager.panelBox].includes(actor));
        const opacities = above.map(actor => actor.opacity);
        const windowsShown = windows.visible;
        hidden.forEach(actor => actor.hide());
        above.forEach(actor => (actor.opacity = 0));
        windows.show();
        let screen;
        try {
            screen = draw();
        } finally {
            hidden.forEach((actor, index) => (actor.visible = shown[index]));
        }
        // The gap is a leftover on the wallpaper actor, so a fresh one is made from
        // the same background, and only it is shown for this second draw. Without
        // a wallpaper there is nothing to fill the gap with: the caller then
        // blanks the chat window out itself.
        let wallpaper = null;
        let fresh = null;
        try {
            const current = Main.layoutManager._backgroundGroup.get_children()
                .find(actor => actor.monitor === monitor.index);
            fresh = new Meta.BackgroundActor({
                meta_display: global.display,
                monitor: monitor.index,
                x: monitor.x,
                y: monitor.y,
                width: monitor.width,
                height: monitor.height,
            });
            fresh.content.background = current.content.background;
            Main.uiGroup.add_child(fresh);
            windows.hide();
            wallpaper = draw();
        } catch (error) {
            console.error(`computer-use: no wallpaper to draw: ${error}`);
        } finally {
            windows.visible = windowsShown;
            above.forEach((actor, index) => (actor.opacity = opacities[index]));
            fresh?.destroy();
        }
        if (!wallpaper) {
            reply('', '');
            return;
        }

        const paths = [this._picturePath(), this._picturePath()];
        const save = (content, path, done) => {
            const stream = Gio.File.new_for_path(path)
                .replace(null, false, Gio.FileCreateFlags.PRIVATE, null);
            Shell.Screenshot.composite_to_stream(content.get_texture(), 0, 0,
                monitor.width * scale, monitor.height * scale,
                1, null, 0, 0, 1, stream, (_source, result) => {
                    try {
                        Shell.Screenshot.composite_to_stream_finish(result);
                        stream.close(null);
                        done();
                    } catch (error) {
                        invocation.return_error_literal(Gio.DBusError, Gio.DBusError.FAILED, `${error}`);
                    }
                });
        };
        save(screen, paths[0], () => save(wallpaper, paths[1], () => reply(...paths)));
    }

    _picturePath() {
        return GLib.build_filenamev([GLib.get_user_runtime_dir(),
            `computer-use-${GLib.uuid_string_random()}.png`]);
    }

    // the user's own mouse
    Pointer() {
        const [x, y] = global.get_pointer();
        return [x, y];
    }

    // Points at a spot on the screen. In a window behind others the card shows it.
    Point(id, x, y, pressed) {
        if (this._takenOver)
            this.Raise(id);
        this.Watch(id);
        if (this._inCard()) {
            const {scale, frame} = this._cardView;
            const left = Math.round((x - frame.x) * scale);
            const top = Math.round((y - frame.y) * scale);
            const size = CARD_CURSOR / this._cursor.icon_size;
            this._cursor.hide();
            this._glideCursor(this._cardCursor, left - HOTSPOT_X * size, top - HOTSPOT_Y * size,
                () => pressed && this._ripple(this._cardStage, left, top, 24));
            return;
        }
        this._showCursor();
        this._glideCursor(this._cursor, x - HOTSPOT_X, y - HOTSPOT_Y,
            () => pressed && this._ripple(Main.uiGroup, x, y, 48));
    }

    _glideCursor(cursor, x, y, onComplete) {
        cursor.ease({
            x, y, onComplete,
            duration: GLIDE_MS,
            mode: Clutter.AnimationMode.EASE_IN_OUT_CUBIC,
        });
    }

    _giveFocusBack() {
        const window = global.display.focus_window;
        if (!this._keep || !window || window === this._keep.window)
            return;
        const {opened, since} = this._keep;
        const now = GLib.get_monotonic_time();
        // a slow app takes a while from creating its window to showing it
        if (opened.get(window) === null)
            opened.set(window, now);
        const start = opened.get(window) ?? (window === this._watched ? since : 0);
        // a dialog of the window you are in belongs in front of it
        if (now > start + KEEP_FOCUS_US || this._youSwitched() ||
            window.get_transient_for() === this._keep.window) {
            opened.delete(window);
            this._keep.window = window;
        } else if (this._windows().includes(this._keep.window)) {
            Main.activateWindow(this._keep.window);
        }
    }

    // Whether the window with the keyboard changed because of you: with the mouse on
    // it, or through a shortcut, the overview or the dock.
    _youSwitched() {
        const {BUTTON1_MASK, MOD1_MASK, MOD4_MASK} = Clutter.ModifierType;
        const [x, y, held] = global.get_pointer();
        const justNow = global.backend.get_core_idle_monitor().get_idletime() < 500;
        return (held & (BUTTON1_MASK | MOD1_MASK | MOD4_MASK)) !== 0 || Main.overview.visible ||
            Main.actionMode !== Shell.ActionMode.NORMAL || justNow && !this._windowAt(x, y);
    }

    // bottom to top
    _windows() {
        return global.get_window_actors()
            .map(actor => actor.meta_window)
            .filter(window => [Meta.WindowType.NORMAL, Meta.WindowType.DIALOG,
                Meta.WindowType.MODAL_DIALOG].includes(window.get_window_type()));
    }

    // an area minus the rectangles covering it, as a list of areas
    _visible(area, holes) {
        return holes.reduce((parts, hole) => parts.flatMap(([x, y, width, height]) => {
            const left = Math.max(x, hole.x);
            const top = Math.max(y, hole.y);
            const right = Math.min(x + width, hole.x + hole.width);
            const bottom = Math.min(y + height, hole.y + hole.height);
            if (right <= left || bottom <= top)
                return [[x, y, width, height]];
            return [
                [x, y, width, top - y],
                [x, bottom, width, y + height - bottom],
                [x, top, left - x, bottom - top],
                [right, top, x + width - right, bottom - top],
            ].filter(([, , w, h]) => w > 0 && h > 0);
        }), [area]);
    }

    _padded(x, y, width, height, pad) {
        return [Math.floor(x - pad), Math.floor(y - pad),
            Math.ceil(width + 2 * pad), Math.ceil(height + 2 * pad)];
    }

    _buildNotice() {
        this._noticeShown = false;
        this._notice = new St.Widget({
            layout_manager: new Clutter.BinLayout(),
            visible: false,
            reactive: false,
        });
        this._glow = new St.Widget({
            style_class: 'computer-use-glow',
            x_expand: true,
            y_expand: true,
        });
        this._dot = new St.Widget({
            style_class: 'computer-use-dot',
            y_align: Clutter.ActorAlign.CENTER,
        });
        const row = new St.BoxLayout({style_class: 'computer-use-notice'});
        this._noticeText = new St.Label({
            style_class: 'computer-use-text',
            y_align: Clutter.ActorAlign.CENTER,
        });
        row.add_child(this._dot);
        row.add_child(this._noticeText);
        this._notice.add_child(this._glow);
        this._notice.add_child(row);
        this._notice.connect('notify::mapped', () => this._pulseNotice());
        global.window_group.add_child(this._notice);
    }

    _buildCard() {
        this._card = new St.BoxLayout({
            style_class: 'computer-use-card',
            orientation: Clutter.Orientation.VERTICAL,
            visible: false,
            reactive: false,
        });
        const row = new St.BoxLayout({style_class: 'computer-use-card-title'});
        this._cardDot = new St.Widget({
            style_class: 'computer-use-dot',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._cardText = new St.Label({
            style_class: 'computer-use-text',
            y_align: Clutter.ActorAlign.CENTER,
        });
        row.add_child(this._cardDot);
        row.add_child(this._cardText);
        this._cardStage = new St.Widget({
            layout_manager: new Clutter.FixedLayout(),
            x_align: Clutter.ActorAlign.CENTER,
            clip_to_allocation: true,
        });
        this._cardPicture = new Clutter.Clone();
        this._cardCursor = new St.Icon({
            gicon: Gio.icon_new_for_string(`${this.path}/cursor.svg`),
            icon_size: CARD_CURSOR,
        });
        this._cardStage.add_child(this._cardPicture);
        this._cardStage.add_child(this._cardCursor);
        this._card.add_child(row);
        this._card.add_child(this._cardStage);
        this._card.connect('notify::mapped', () => {
            if (this._card.mapped)
                this._pulse(this._cardDot, 90, 700);
        });
        Main.uiGroup.add_child(this._card);
        this._cardView = null;
        this._cardSignals = [];
    }

    _showInCard(window) {
        if (window === this._watched)
            return;
        this._cardSignals.forEach(id => this._watched.disconnect(id));
        this._cardSignals = [];
        this._watched = window;
        if (window) {
            this._cardSignals = [
                window.connect('size-changed', () => this._placeCard()),
                window.connect('unmanaging', () => this._showInCard(null)),
            ];
            this._cardText.text = `Claude is using ${this._app(window).name}`;
            this._cardCursor.set_position(CARD_WIDTH / 2, CARD_HEIGHT / 2);
        }
        this._cardPicture.source = window?.get_compositor_private() ?? null;
        this._placeCard();
    }

    // the app is somewhere you are not looking
    _inCard() {
        return this._watched !== null && this._watched !== global.display.focus_window;
    }

    // Bottom left, showing the whole window. Being drawn here also keeps an app
    // updating while other windows cover it.
    _placeCard() {
        if (!this._inCard()) {
            this._card.hide();
            return;
        }
        const window = this._watched;
        const frame = window.get_frame_rect();
        const buffer = window.get_buffer_rect();
        const scale = Math.min(CARD_WIDTH / frame.width, CARD_HEIGHT / frame.height, 1);
        this._cardView = {scale, frame};
        this._cardStage.set_size(Math.round(frame.width * scale), Math.round(frame.height * scale));
        this._cardPicture.set_scale(scale, scale);
        this._cardPicture.set_position((buffer.x - frame.x) * scale, (buffer.y - frame.y) * scale);

        const area = Main.layoutManager.getWorkAreaForMonitor(Main.layoutManager.primaryIndex);
        const [, height] = this._card.get_preferred_height(-1);
        this._card.set_position(area.x + MARGIN, area.y + area.height - MARGIN - height);
        Main.uiGroup.set_child_above_sibling(this._card, null);
        this._card.show();
    }

    // top right corner, a bit over half the screen high
    _compactRect(area) {
        return {
            x: area.x + area.width - COMPACT_WIDTH - MARGIN,
            y: area.y + MARGIN,
            width: COMPACT_WIDTH,
            height: Math.round(area.height * COMPACT_HEIGHT),
        };
    }

    // centred in the chat window, above its input area, or at the top of the screen if
    // there is no chat window
    _noticeRect() {
        const chat = this._claudeRect;
        const area = chat ?? Main.layoutManager.getWorkAreaForMonitor(Main.layoutManager.primaryIndex);
        const [, width] = this._notice.get_preferred_width(-1);
        const [, height] = this._notice.get_preferred_height(width);
        return {
            x: Math.round(area.x + area.width / 2 - width / 2),
            y: chat ? area.y + area.height - INPUT_HEIGHT - NOTICE_GAP - height : area.y + MARGIN,
            width,
            height,
        };
    }

    // The notice belongs to the chat window: it moves with it, stacks just above it
    // and goes when it goes, so windows raised over the chat window cover it too.
    _placeNotice() {
        if (!this._noticeShown)
            return;
        const actor = this._claude?.get_compositor_private();
        this._notice.visible = !actor || actor.visible;
        const {x, y} = this._noticeRect();
        this._notice.set_position(x, y);
        global.window_group.set_child_above_sibling(this._notice, actor ?? null);
    }

    _showNotice() {
        this._noticeShown = true;
        this._noticeText.text = NOTICE_TEXT;
        this._notice.show();
        this._placeNotice();
        this._notice.opacity = 0;
        this._notice.ease({
            opacity: 255,
            duration: 300,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
    }

    _hideNotice() {
        this._noticeShown = false;
        for (const actor of [this._notice, this._glow, this._dot])
            actor.remove_all_transitions();
        this._glow.opacity = 255;
        this._dot.opacity = 255;
        this._notice.hide();
    }

    _pulse(actor, low, duration) {
        actor.remove_all_transitions();
        actor.opacity = 255;
        actor.ease({
            opacity: low,
            duration,
            repeatCount: -1,
            autoReverse: true,
            mode: Clutter.AnimationMode.EASE_IN_OUT_SINE,
        });
    }

    // nothing animates while it is not on screen, so this runs each time it appears
    _pulseNotice() {
        if (!this._notice.mapped)
            return;
        this._pulse(this._glow, 110, 1000);
        this._pulse(this._dot, 90, 700);
    }

    _showCursor() {
        if (!this._cursor.visible) {
            const monitor = Main.layoutManager.primaryMonitor;
            this._cursor.set_position(monitor.x + monitor.width / 2,
                monitor.y + monitor.height / 2);
            this._cursor.show();
        }
        Main.uiGroup.set_child_above_sibling(this._cursor, null);
    }

    _ripple(parent, x, y, size) {
        const ring = new St.Widget({
            style: `border: ${size / 16}px solid #d97757; border-radius: ${size / 2}px;`,
            width: size,
            height: size,
            x: x - size / 2,
            y: y - size / 2,
            scale_x: 0.2,
            scale_y: 0.2,
        });
        ring.set_pivot_point(0.5, 0.5);
        parent.add_child(ring);
        if (parent === Main.uiGroup)
            parent.set_child_above_sibling(this._cursor, null);
        ring.ease({
            scale_x: 1,
            scale_y: 1,
            opacity: 0,
            duration: GLIDE_MS,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onStopped: () => ring.destroy(),
        });
    }

    _followClaude() {
        this._unfollowClaude();
        const window = this._windows().find(w => this._isClaude(w));
        if (!window)
            return;
        this._claude = window;
        const follow = () => {
            this._claudeRect = window.get_frame_rect();
            this._placeNotice();
        };
        this._followed = [
            window.connect('unmanaging', () => {
                this._closing.add(window);
                this._claude = null;
            }),
            ...['size-changed', 'position-changed'].map(name => window.connect(name, follow)),
        ];
        this._shown = window.get_compositor_private().connect('notify::visible', () => this._placeNotice());
        this._claudeRect = window.get_frame_rect();
    }

    _unfollowClaude() {
        const window = this._claude;
        this._claude = null;
        this._claudeRect = null;
        if (!window)
            return;
        // still needed while it glides back
        const [, ...moves] = this._followed;
        moves.forEach(id => window.disconnect(id));
        window.get_compositor_private().disconnect(this._shown);
    }

    // Windows of apps you did not allow are minimized, so they are neither seen nor in
    // the way.
    _putWindowsAway() {
        const windows = this._windows();
        this._putAway = {
            focus: global.display.focus_window,
            windows,
            minimized: windows.filter(w => this._isPrivate(w) && !this._isClaude(w) &&
                !w.minimized && w.can_minimize()),
        };
        this._putAway.minimized.forEach(window => window.minimize());
    }

    _bringWindowsBack() {
        const away = this._putAway;
        this._putAway = null;
        if (!away)
            return;
        const open = this._windows();
        away.minimized.filter(w => open.includes(w)).forEach(window => window.unminimize());
        // back in the order they were in, bottom to top
        away.windows.filter(w => open.includes(w) && !w.minimized).forEach(window => window.raise());
        if (open.includes(away.focus))
            away.focus.activate(global.get_current_time());
    }

    _compactClaude() {
        const window = this._claude;
        if (this._saved || !window)
            return;
        const maximized = window.is_maximized();
        const {x, y, width, height} = window.get_frame_rect();
        this._saved = {window, maximized, rect: {x, y, width, height}};
        if (maximized)
            window.unmaximize();
        this._glide(window, this._compactRect(window.get_work_area_current_monitor()), true);
    }

    _restoreClaude() {
        const saved = this._saved;
        this._saved = null;
        // the window may have been closed in the meantime
        if (!saved || this._closing.has(saved.window) || !this._windows().includes(saved.window))
            return;
        if (saved.maximized)
            saved.window.maximize();
        else
            this._glide(saved.window, saved.rect);
    }

    _glide(window, target, keepInside = false) {
        const actor = window.get_compositor_private();
        const from = window.get_frame_rect();
        const apply = () => {
            // closing the window ends the animation too, and moving it then crashes GNOME
            if (this._closing.has(window))
                return;
            actor.set_scale(1, 1);
            actor.translation_x = 0;
            actor.translation_y = 0;
            window.move_resize_frame(true,
                target.x, target.y, target.width, target.height);
            this._settle(window, target, keepInside);
        };
        actor.remove_all_transitions();
        // hidden windows don't animate, so the callback would never run
        if (!actor.mapped) {
            apply();
            return;
        }
        actor.set_pivot_point(0, 0);
        actor.ease({
            translation_x: target.x - from.x,
            translation_y: target.y - from.y,
            scale_x: target.width / from.width,
            scale_y: target.height / from.height,
            duration: GLIDE_MS,
            mode: Clutter.AnimationMode.EASE_IN_OUT_CUBIC,
            onStopped: apply,
        });
    }

    // The compositor can place a window again once its new size arrives, and some
    // apps refuse to get as narrow as asked, so check where it ended up.
    _settle(window, target, keepInside) {
        if (this._timer)
            GLib.source_remove(this._timer);
        this._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 300, () => {
            this._timer = 0;
            if (this._closing.has(window))
                return GLib.SOURCE_REMOVE;
            const rect = window.get_frame_rect();
            let x = target.x;
            if (keepInside) {
                const area = window.get_work_area_current_monitor();
                x = Math.min(x, area.x + area.width - MARGIN - rect.width);
            }
            if (rect.x !== x || rect.y !== target.y)
                window.move_frame(true, x, target.y);
            return GLib.SOURCE_REMOVE;
        });
    }

    _unwatch() {
        if (this._watch)
            Gio.bus_unwatch_name(this._watch);
        this._watch = 0;
    }
}

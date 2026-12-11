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
    <method name="Begin"/>
    <method name="End"/>
    <method name="Windows">
      <arg type="s" direction="out"/>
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
      <arg type="s" direction="out" name="screen"/>
      <arg type="s" direction="out" name="wallpaper"/>
    </method>
    <method name="Point">
      <arg type="d" direction="in" name="x"/>
      <arg type="d" direction="in" name="y"/>
      <arg type="b" direction="in" name="pressed"/>
    </method>
  </interface>
</node>`;

const COMPACT_WIDTH = 440;
const COMPACT_HEIGHT = 0.6; // of the screen height
const MARGIN = 12;
// the notice sits just above the chat input at the bottom of the window
const INPUT_HEIGHT = 130;
const NOTICE_GAP = 12;
const NOTICE_TEXT = 'Claude is using your screen';
// padding around areas that are blanked out of screenshots
const WINDOW_PAD = 6;
const GLOW_PAD = 30;
const GLIDE_MS = 400;
// tip of the arrow inside cursor.svg
const HOTSPOT_X = 5;
const HOTSPOT_Y = 4;

export default class ComputerUseExtension extends Extension {
    enable() {
        this._buildNotice();
        this._cursor = new St.Icon({
            gicon: Gio.icon_new_for_string(`${this.path}/cursor.svg`),
            icon_size: 36,
            visible: false,
        });
        Main.uiGroup.add_child(this._cursor);

        this._saved = null;
        this._claudeRect = null;
        this._followed = null;
        this._shown = 0;
        this._restacked = 0;
        this._watch = 0;
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE, this);
        this._dbus.export(Gio.DBus.session, '/local/ComputerUse');
    }

    disable() {
        this.End();
        if (this._timer)
            GLib.source_remove(this._timer);
        this._timer = 0;
        this._dbus.unexport();
        this._dbus = null;
        this._cursor.destroy();
        this._cursor = null;
        this._notice.destroy();
        this._notice = null;
    }

    BeginAsync(_params, invocation) {
        this._unwatch();
        // tidy up if the caller exits without calling End
        this._watch = Gio.bus_watch_name(Gio.BusType.SESSION, invocation.get_sender(),
            Gio.BusNameWatcherFlags.NONE, null, () => this.End());
        Main.overview.hide();
        this._compactClaude();
        this._showNotice();
        this._showCursor();
        invocation.return_value(null);
    }

    End() {
        this._unwatch();
        this._cursor.hide();
        this._hideNotice();
        this._restoreClaude();
    }

    Windows() {
        return JSON.stringify(this._windows().map(window => {
            const {x, y, width, height} = window.get_frame_rect();
            return {
                id: window.get_stable_sequence(),
                pid: window.get_pid(),
                app: window.get_wm_class(),
                title: window.get_title(),
                x, y, width, height,
            };
        }));
    }

    Raise(id) {
        const window = this._windows().find(w => w.get_stable_sequence() === id);
        if (!window)
            return;
        // raises and focuses, so the app is drawn as the active window
        Main.activateWindow(window);
    }

    // Areas that must stay out of a whole-screen shot, as [x, y, width, height].
    // Only the parts of the chat window and notice that are really visible: where
    // another window covers them there is nothing to hide, and that window is kept.
    Masked() {
        const windows = this._windows();
        const above = window => windows.slice(windows.indexOf(window) + 1)
            .filter(w => !w.minimized).map(w => w.get_frame_rect());
        const areas = [];
        for (const window of windows) {
            const actor = window.get_compositor_private();
            if (!/claude/i.test(window.get_wm_class() ?? '') || window.minimized || !actor)
                continue;
            const [x, y] = actor.get_transformed_position();
            const [width, height] = actor.get_transformed_size();
            areas.push(...this._visible(this._padded(x, y, width, height, WINDOW_PAD), above(window)));
        }
        if (this._noticeShown && this._notice.visible) {
            const {x, y, width, height} = this._noticeRect();
            const holes = this._saved ? above(this._saved.window) : [];
            areas.push(...this._visible(this._padded(x, y, width, height, GLOW_PAD), holes));
        }
        return JSON.stringify(areas);
    }

    // The window's own picture as a PNG file, even where other windows cover it.
    // The caller reads the file and deletes it.
    Capture(id) {
        const window = this._windows().find(w => w.get_stable_sequence() === id);
        const actor = window?.get_compositor_private();
        if (!this._watch || !actor)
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

    // The whole screen as a PNG file, drawn with the chat window and the notice
    // switched off for that one draw, so what lies under them shows instead.
    // The draw finishes before anything is shown again, so you never see a flicker.
    // GNOME does not draw the wallpaper under an opaque window, so the chat window
    // leaves a transparent gap. The wallpaper comes as a second file, drawn on its
    // own, for the caller to put under the first. Both files are for the caller to
    // read and delete.
    ScreenAsync(_params, invocation) {
        const reply = (screen, wallpaper) =>
            invocation.return_value(new GLib.Variant('(ss)', [screen, wallpaper]));
        if (!this._watch) {
            reply('', '');
            return;
        }
        const monitor = Main.layoutManager.primaryMonitor;
        const rect = new Mtk.Rectangle({
            x: monitor.x,
            y: monitor.y,
            width: monitor.width,
            height: monitor.height,
        });
        const scale = monitor.geometry_scale;
        const draw = () => global.stage.paint_to_content(rect, scale,
            global.stage.get_color_state(), Clutter.PaintFlag.NO_CURSORS);

        const hidden = this._windows()
            .filter(window => /claude/i.test(window.get_wm_class() ?? ''))
            .map(window => window.get_compositor_private())
            .filter(actor => actor);
        if (this._noticeShown)
            hidden.push(this._notice);
        const shown = hidden.map(actor => actor.visible);
        hidden.forEach(actor => actor.hide());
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
            global.window_group.hide();
            wallpaper = draw();
        } catch (error) {
            console.error(`computer-use: no wallpaper to draw: ${error}`);
        } finally {
            global.window_group.show();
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

    Point(x, y, pressed) {
        this._showCursor();
        this._cursor.ease({
            x: x - HOTSPOT_X,
            y: y - HOTSPOT_Y,
            duration: GLIDE_MS,
            mode: Clutter.AnimationMode.EASE_IN_OUT_CUBIC,
            onComplete: () => {
                if (pressed)
                    this._ripple(x, y);
            },
        });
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
        row.add_child(this._dot);
        row.add_child(new St.Label({
            text: NOTICE_TEXT,
            style_class: 'computer-use-text',
            y_align: Clutter.ActorAlign.CENTER,
        }));
        this._notice.add_child(this._glow);
        this._notice.add_child(row);
        global.window_group.add_child(this._notice);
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

    // centred in the chat window as it really is, above its input area
    _noticeRect() {
        const compact = this._claudeRect ?? this._compactRect(
            Main.layoutManager.getWorkAreaForMonitor(Main.layoutManager.primaryIndex));
        const [, width] = this._notice.get_preferred_width(-1);
        const [, height] = this._notice.get_preferred_height(width);
        return {
            x: Math.round(compact.x + compact.width / 2 - width / 2),
            y: compact.y + compact.height - INPUT_HEIGHT - NOTICE_GAP - height,
            width,
            height,
        };
    }

    // The notice belongs to the chat window: it moves with it, stacks just above it
    // and goes when it goes, so windows raised over the chat window cover it too.
    _placeNotice() {
        if (!this._noticeShown)
            return;
        const actor = this._saved?.window.get_compositor_private();
        this._notice.visible = !actor || actor.visible;
        const {x, y} = this._noticeRect();
        this._notice.set_position(x, y);
        global.window_group.set_child_above_sibling(this._notice, actor ?? null);
    }

    _showNotice() {
        this._noticeShown = true;
        this._notice.show();
        this._placeNotice();
        this._restacked = global.display.connect('restacked', () => this._placeNotice());
        this._notice.opacity = 0;
        this._notice.ease({
            opacity: 255,
            duration: 300,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
        this._pulse(this._glow, 110, 255, 1000);
        this._pulse(this._dot, 90, 255, 700);
    }

    _hideNotice() {
        this._noticeShown = false;
        if (this._restacked)
            global.display.disconnect(this._restacked);
        this._restacked = 0;
        for (const actor of [this._notice, this._glow, this._dot])
            actor.remove_all_transitions();
        this._glow.opacity = 255;
        this._dot.opacity = 255;
        this._notice.hide();
    }

    _pulse(actor, low, high, duration, toLow = true) {
        actor.ease({
            opacity: toLow ? low : high,
            duration,
            mode: Clutter.AnimationMode.EASE_IN_OUT_SINE,
            onComplete: () => {
                if (this._noticeShown)
                    this._pulse(actor, low, high, duration, !toLow);
            },
        });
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

    _ripple(x, y) {
        const ring = new St.Widget({
            style: 'border: 3px solid #d97757; border-radius: 24px;',
            width: 48,
            height: 48,
            x: x - 24,
            y: y - 24,
            scale_x: 0.2,
            scale_y: 0.2,
        });
        ring.set_pivot_point(0.5, 0.5);
        Main.uiGroup.add_child(ring);
        Main.uiGroup.set_child_above_sibling(this._cursor, null);
        ring.ease({
            scale_x: 1,
            scale_y: 1,
            opacity: 0,
            duration: GLIDE_MS,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onStopped: () => ring.destroy(),
        });
    }

    _compactClaude() {
        if (this._saved)
            return;
        const window = this._windows().find(w => /claude/i.test(w.get_wm_class() ?? ''));
        if (!window)
            return;
        const maximized = window.is_maximized();
        const {x, y, width, height} = window.get_frame_rect();
        this._saved = {window, maximized, rect: {x, y, width, height}};
        if (maximized)
            window.unmaximize();

        const compact = this._compactRect(window.get_work_area_current_monitor());
        this._claudeRect = compact;
        // apps can end up wider than asked, so follow the real window
        const follow = () => {
            this._claudeRect = window.get_frame_rect();
            this._placeNotice();
        };
        this._followed = ['size-changed', 'position-changed'].map(name => window.connect(name, follow));
        const actor = window.get_compositor_private();
        this._shown = actor.connect('notify::visible', () => this._placeNotice());
        this._glide(window, compact, true);
    }

    _restoreClaude() {
        const saved = this._saved;
        this._saved = null;
        const followed = this._followed;
        const shown = this._shown;
        this._claudeRect = null;
        this._followed = null;
        this._shown = 0;
        // the window may have been closed in the meantime
        if (!saved || !this._windows().includes(saved.window))
            return;
        followed?.forEach(id => saved.window.disconnect(id));
        if (shown)
            saved.window.get_compositor_private().disconnect(shown);
        if (saved.maximized)
            saved.window.maximize();
        else
            this._glide(saved.window, saved.rect);
    }

    _glide(window, target, keepInside = false) {
        const actor = window.get_compositor_private();
        const from = window.get_frame_rect();
        const apply = () => {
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

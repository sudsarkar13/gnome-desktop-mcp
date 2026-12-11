import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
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
    <method name="Point">
      <arg type="d" direction="in" name="x"/>
      <arg type="d" direction="in" name="y"/>
      <arg type="b" direction="in" name="pressed"/>
    </method>
  </interface>
</node>`;

const COMPACT_WIDTH = 440;
const MARGIN = 12;
const GLIDE_MS = 400;
// tip of the arrow inside cursor.svg
const HOTSPOT_X = 5;
const HOTSPOT_Y = 4;

export default class ComputerUseExtension extends Extension {
    enable() {
        this._cursor = new St.Icon({
            gicon: Gio.icon_new_for_string(`${this.path}/cursor.svg`),
            icon_size: 36,
            visible: false,
        });
        Main.uiGroup.add_child(this._cursor);

        this._saved = null;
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
    }

    BeginAsync(_params, invocation) {
        this._unwatch();
        // tidy up if the caller exits without calling End
        this._watch = Gio.bus_watch_name(Gio.BusType.SESSION, invocation.get_sender(),
            Gio.BusNameWatcherFlags.NONE, null, () => this.End());
        Main.overview.hide();
        this._compactClaude();
        this._showCursor();
        invocation.return_value(null);
    }

    End() {
        this._unwatch();
        this._cursor.hide();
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
        if (window.minimized)
            window.unminimize();
        window.raise();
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

        const area = window.get_work_area_current_monitor();
        this._glide(window, {
            x: area.x + area.width - COMPACT_WIDTH - MARGIN,
            y: area.y + MARGIN,
            width: COMPACT_WIDTH,
            height: area.height - 2 * MARGIN,
        });
    }

    _restoreClaude() {
        const saved = this._saved;
        this._saved = null;
        // the window may have been closed in the meantime
        if (!saved || !this._windows().includes(saved.window))
            return;
        if (saved.maximized)
            saved.window.maximize();
        else
            this._glide(saved.window, saved.rect);
    }

    _glide(window, target) {
        const actor = window.get_compositor_private();
        const from = window.get_frame_rect();
        const apply = () => {
            actor.set_scale(1, 1);
            actor.translation_x = 0;
            actor.translation_y = 0;
            window.move_resize_frame(true,
                target.x, target.y, target.width, target.height);
            this._keepOnScreen(window);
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

    // some apps refuse to get as narrow as asked
    _keepOnScreen(window) {
        if (this._timer)
            GLib.source_remove(this._timer);
        this._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 300, () => {
            this._timer = 0;
            const area = window.get_work_area_current_monitor();
            const rect = window.get_frame_rect();
            const right = area.x + area.width - MARGIN;
            if (rect.x + rect.width > right)
                window.move_frame(true, right - rect.width, rect.y);
            return GLib.SOURCE_REMOVE;
        });
    }

    _unwatch() {
        if (this._watch)
            Gio.bus_unwatch_name(this._watch);
        this._watch = 0;
    }
}

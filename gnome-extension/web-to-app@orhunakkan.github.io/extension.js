import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const APP_ID_PREFIX = 'io.github.orhunakkan.WebToApp.';
const MANAGER_DESKTOP_ID = 'io.github.orhunakkan.WebToApp.desktop';

function isWebApp(window) {
    if (window.get_window_type() !== Meta.WindowType.NORMAL)
        return false;
    if (window.get_transient_for() !== null)
        return false;
    const app = Shell.WindowTracker.get_default().get_window_app(window);
    const id = app?.get_id();
    return Boolean(id && id.startsWith(APP_ID_PREFIX) && id !== MANAGER_DESKTOP_ID);
}

function isMaximized(window) {
    if (typeof window.is_maximized === 'function')
        return window.is_maximized();
    if (typeof window.get_maximized === 'function')
        return window.get_maximized() === Meta.MaximizeFlags.BOTH;
    return false;
}

function maximizeWindow(window) {
    if (!window.can_maximize() || isMaximized(window))
        return;
    if (window.maximize.length === 0)
        window.maximize();
    else
        window.maximize(Meta.MaximizeFlags.BOTH);
}

export default class WebToAppExtension extends Extension {
    enable() {
        this._pending = new Map();
        this._createdId = global.display.connect('window-created', (_display, window) => {
            // Try immediately so Wayland configures the window maximized before
            // Chrome renders its first frame, avoiding a visible resize jump.
            if (isWebApp(window))
                maximizeWindow(window);

            const actor = window.get_compositor_private();
            const cleanup = () => {
                const entry = this._pending.get(window);
                if (!entry)
                    return;
                this._pending.delete(window);
                window.disconnect(entry.wmClass);
                window.disconnect(entry.unmanaged);
                if (entry.actor) {
                    entry.actor.disconnect(entry.firstFrame);
                    entry.actor.disconnect(entry.destroy);
                }
            };

            const entry = {
                actor,
                wmClass: window.connect('notify::wm-class', () => {
                    if (isWebApp(window))
                        maximizeWindow(window);
                }),
                unmanaged: window.connect('unmanaged', cleanup),
                firstFrame: 0,
                destroy: 0,
            };
            if (actor) {
                entry.firstFrame = actor.connect('first-frame', () => {
                    cleanup();
                    if (isWebApp(window))
                        maximizeWindow(window);
                });
                entry.destroy = actor.connect('destroy', cleanup);
            }
            this._pending.set(window, entry);
        });
    }

    disable() {
        if (this._createdId) {
            global.display.disconnect(this._createdId);
            this._createdId = null;
        }
        if (this._pending) {
            for (const [window, entry] of this._pending) {
                window.disconnect(entry.wmClass);
                window.disconnect(entry.unmanaged);
                if (entry.actor) {
                    entry.actor.disconnect(entry.firstFrame);
                    entry.actor.disconnect(entry.destroy);
                }
            }
            this._pending.clear();
            this._pending = null;
        }
    }
}

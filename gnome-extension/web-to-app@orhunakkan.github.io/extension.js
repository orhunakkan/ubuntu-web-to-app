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

function maximizeWindow(window) {
    if (!window.can_maximize())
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
            const actor = window.get_compositor_private();
            if (!actor)
                return;
            const cleanup = () => {
                const ids = this._pending.get(actor);
                if (!ids)
                    return;
                this._pending.delete(actor);
                actor.disconnect(ids.firstFrame);
                actor.disconnect(ids.destroy);
            };
            const ids = {
                firstFrame: actor.connect('first-frame', () => {
                    cleanup();
                    if (isWebApp(window))
                        maximizeWindow(window);
                }),
                destroy: actor.connect('destroy', cleanup),
            };
            this._pending.set(actor, ids);
        });
    }

    disable() {
        if (this._createdId) {
            global.display.disconnect(this._createdId);
            this._createdId = null;
        }
        if (this._pending) {
            for (const [actor, ids] of this._pending) {
                actor.disconnect(ids.firstFrame);
                actor.disconnect(ids.destroy);
            }
            this._pending.clear();
            this._pending = null;
        }
    }
}

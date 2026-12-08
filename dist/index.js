(function (DFL, SP_REACT) {
  'use strict';

  var PLUGIN_NAME = 'Steam Powerkey';
  var ACTION_EVENT = 'steam_powerkey_action';
  var alive = true;
  var menuOpen = false;

  var getOpenSideMenu = function () {
    try {
      var R = DFL.Router;
      var W = R && R.WindowStore;
      var win =
        W &&
        (W.GamepadUIMainWindowInstance ||
          (W.SteamUIWindows && W.SteamUIWindows[0]));
      var menu = win && win.MenuStore;
      if (menu && menu.GetOpenSideMenu) return menu.GetOpenSideMenu();
    } catch (e) {}
    return null;
  };

  var isMenuOpen = function () {
    var state = getOpenSideMenu();
    if (state !== null) return state !== 0;
    return menuOpen;
  };

  var onAction = function (action) {
    if (!alive) return;
    if (action === 'menu') {
      try {
        if (isMenuOpen()) {
          DFL.Navigation.CloseSideMenus();
          menuOpen = false;
        } else {
          DFL.Navigation.OpenMainMenu();
          menuOpen = true;
        }
      } catch (e) {
        console.error('steam-powerkey: toggle menu failed', e);
      }
    } else if (action === 'power') {
      try {
        DFL.Navigation.OpenPowerMenu();
        menuOpen = false;
      } catch (e) {
        console.error('steam-powerkey: open power menu failed', e);
      }
    }
  };

  var getEventMap = function () {
    var loader = window.DeckyPluginLoader;
    if (!loader || !loader.pluginEventListeners) return null;
    var map = loader.pluginEventListeners.get(PLUGIN_NAME);
    if (!map) {
      map = new Map();
      loader.pluginEventListeners.set(PLUGIN_NAME, map);
    }
    return map;
  };

  var register = function (api) {
    if (!alive) return;
    if (api && api.addEventListener) {
      api.addEventListener(ACTION_EVENT, onAction);
      return;
    }
    var map = getEventMap();
    if (!map) return;
    var set = map.get(ACTION_EVENT);
    if (!set) {
      set = new Set();
      map.set(ACTION_EVENT, set);
    }
    set.add(onAction);
  };

  register(null);

  var index = DFL.definePlugin(function (serverApi) {
    register(serverApi);
    return {
      title: SP_REACT.createElement(
        'div',
        { className: DFL.staticClasses.Title },
        PLUGIN_NAME
      ),
      content: SP_REACT.createElement(
        'div',
        null,
        'Short press toggles the Steam menu. Long press opens power options.'
      ),
      icon: SP_REACT.createElement('div', null, '⏻'),
      onDismount: function () {
        alive = false;
        if (serverApi && serverApi.removeEventListener) {
          serverApi.removeEventListener(ACTION_EVENT, onAction);
        }
        var map = getEventMap();
        if (map) {
          var set = map.get(ACTION_EVENT);
          if (set) set.delete(onAction);
        }
      },
    };
  });

  return index;
})(DFL, SP_REACT);
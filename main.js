const {
  app,
  BrowserWindow,
  Tray,
  Menu,
  nativeImage,
  ipcMain,
} = require('electron');
const path = require('path');

// ── Single instance lock ─────────────────────────────────────────────────────
const gotTheLock = app.requestSingleInstanceLock();
if (!gotTheLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) {
      if (!win.isVisible()) win.show();
      win.focus();
    }
  });
}

// ── State ────────────────────────────────────────────────────────────────────
let win = null;
let tray = null;
let alwaysOnTop = true;

// ── Autoplay / media flags ───────────────────────────────────────────────────
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');
app.commandLine.appendSwitch('enable-features', 'WebRTC');

// ── Window factory ───────────────────────────────────────────────────────────
function createWindow() {
  win = new BrowserWindow({
    width: 360,
    height: 300,
    frame: false,
    transparent: true,
    alwaysOnTop: alwaysOnTop,
    skipTaskbar: true,
    resizable: false,
    movable: true,
    show: false,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      preload: path.join(__dirname, 'preload.js'),
    },
  });

  // Grant microphone / media permissions automatically
  win.webContents.session.setPermissionRequestHandler(
    (webContents, permission, callback) => {
      const allowed = ['microphone', 'media', 'audioCapture', 'notifications'];
      callback(allowed.includes(permission));
    }
  );

  // Also handle permission checks (Chrome 86+)
  win.webContents.session.setPermissionCheckHandler(
    (webContents, permission) => {
      const allowed = ['microphone', 'media', 'audioCapture'];
      return allowed.includes(permission);
    }
  );

  win.loadURL('https://voice.woodlinetechnologies.com/voice');

  // Hide to tray instead of closing
  win.on('close', (e) => {
    e.preventDefault();
    win.hide();
    updateTrayMenu();
  });

  win.once('ready-to-show', () => {
    win.show();
  });
}

// ── Tray factory ─────────────────────────────────────────────────────────────
function createTray() {
  const iconPath = path.join(__dirname, 'assets', 'icon.png');
  const icon = nativeImage.createFromPath(iconPath);
  tray = new Tray(icon.isEmpty() ? nativeImage.createEmpty() : icon);
  tray.setToolTip('Woody');

  // Left-click: toggle show/hide
  tray.on('click', () => {
    toggleWindow();
  });

  updateTrayMenu();
}

function updateTrayMenu() {
  const isVisible = win && win.isVisible();

  const contextMenu = Menu.buildFromTemplate([
    {
      label: isVisible ? 'Hide Woody' : 'Show Woody',
      click: () => toggleWindow(),
    },
    { type: 'separator' },
    {
      label: 'Always on Top',
      type: 'checkbox',
      checked: alwaysOnTop,
      click: (menuItem) => {
        alwaysOnTop = menuItem.checked;
        if (win) win.setAlwaysOnTop(alwaysOnTop);
        updateTrayMenu();
      },
    },
    { type: 'separator' },
    {
      label: 'Quit',
      click: () => {
        // Remove close listener so the app actually quits
        if (win) win.removeAllListeners('close');
        app.quit();
      },
    },
  ]);

  tray.setContextMenu(contextMenu);
}

function toggleWindow() {
  if (!win) return;
  if (win.isVisible()) {
    win.hide();
  } else {
    win.show();
    win.focus();
  }
  updateTrayMenu();
}

// ── App lifecycle ─────────────────────────────────────────────────────────────
app.whenReady().then(() => {
  createWindow();
  createTray();
});

// Keep app alive when window is hidden (all windows "closed" = hidden to tray)
app.on('window-all-closed', (e) => {
  e.preventDefault();
});

// macOS dock click — restore window
app.on('activate', () => {
  if (win && !win.isVisible()) {
    win.show();
  }
});

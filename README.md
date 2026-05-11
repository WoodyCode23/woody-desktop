# Woody Desktop

Always-on-top voice assistant shell for Windows. Loads the Woody voice UI in a small frameless window that lives in the system tray while you game.

## Setup

### Requirements
- Node.js 18+ (Windows)
- npm

### Run locally

```bash
# 1. Copy this folder to your Windows PC, then:
npm install

# 2. Launch (dev mode)
npm start
```

### Build Windows installer

```bash
npm run build
# Output: dist/Woody Setup x.x.x.exe
```

### Regenerate tray icon

```bash
node generate-icon.js
# Writes assets/icon.png (32x32 teal circle, no external deps)
```

## Usage

- **System tray icon** appears on first launch (taskbar hidden by default)
- **Left-click tray** — toggle show/hide window
- **Right-click tray** — context menu:
  - Show/Hide Woody
  - Always on Top (toggle with checkmark)
  - Quit
- **Close button (X)** — hides to tray, does not quit

## Notes

- Microphone permission is granted automatically (required for Web Speech API / "hey woody" wake word)
- Single-instance: launching a second copy focuses the existing window
- `.ico` file required for the Windows installer build — convert `assets/icon.png` to `assets/icon.ico` with any image editor or online tool before running `npm run build`

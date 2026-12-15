# DeskSpan

Span one wallpaper across monitors that don't match.

![One image cut for three mismatched monitors](docs/screenshots/overview.png)

Windows' built-in **Span** wallpaper mode works in pixels. If your monitors are
different sizes or resolutions, sit at different heights, or just have bezels between
them, the picture jumps at every seam: things change size and lines don't line up.

DeskSpan lays your monitors out in real inches, gaps included, and cuts one image so
each screen shows exactly the part that would be behind it. A horizon stays straight
across all your screens, and a circle crossing two monitors stays round.

## Download

**[Download DeskSpan.exe](https://github.com/Neuron89/deskspan/releases/latest/download/DeskSpan.exe)**
(Windows 10/11, about 40 MB)

It's a single portable file with no installer and no admin rights needed. Put it
somewhere permanent (for example `%LOCALAPPDATA%\Programs\DeskSpan\`) and run it.
The exe isn't code-signed, so Windows SmartScreen may warn you the first time:
click **More info**, then **Run anyway**.

## Quick start

### 1. Check your monitors

![Monitors tab](docs/screenshots/monitors.png)

DeskSpan detects each monitor's resolution, position and physical size. If a size
looks wrong, type in the correct diagonal.

### 2. Calibrate

![Calibration grid](docs/screenshots/calibration.png)

Click **Calibrate on screens**. Each monitor shows a full-screen grid. Move the
monitors (see the keys below) until the lines and circles meet across the bezels as
you see them from your chair. Press **Enter** when you're done, then **Save as...**
to keep it as a profile. You only need to do this once.

### 3. Pick an image

![Wallhaven browser](docs/screenshots/wallhaven.png)

Search [Wallhaven](https://wallhaven.cc) from the **Find on Wallhaven** tab, or open
an image of your own. Search results are filtered to images big enough and the right
shape for your desk.

### 4. Crop and apply

![Crop preview](docs/screenshots/crop.png)

Drag the image to position it and use the mouse wheel or slider to zoom. A monitor
outline turns red if its section would be stretched more than 1.3x and look soft.
Click **Apply now** to set it as your wallpaper, or **Add to library** to save it
for later.

### 5. Library and rotation

![Library](docs/screenshots/library.png)

Every wallpaper you cut is saved in the library. Double-click one to put it back on
the desktop, or turn on **Rotation** to switch to a new one every N minutes.

## Calibration keys

| Key | Action |
| --- | --- |
| Tab, 1-9, or click a screen | Select a monitor |
| Arrow keys | Move it 0.05 in (Shift: 0.5 in, Ctrl: 0.01 in) |
| + / - | Make the picture slightly larger or smaller on that monitor |
| Ctrl+Z | Undo |
| R | Reset to where you started |
| G | Re-centre the circles and diagonals on the seams |
| H | Hide or show the control panel |
| Enter | Save and close |
| Esc | Cancel |

You can also drag monitors on the small desk map in the control panel to make big
moves.

**Tips**

- Leave your main monitor where it is and move the others to match it.
- Line up the gaps with the rulers and diagonals first. Only use + / - if a circle
  is clearly a different size on one screen.
- Calibrate from where you normally sit.

## Wallhaven

- **Safe-for-work only.** DeskSpan only requests and shows SFW results, and this
  can't be turned off. You choose the categories (General, Anime, People).
- **API key (optional).** A Wallhaven API key can be saved in settings. It is stored
  only on your PC and is sent only to Wallhaven.
- **Privacy.** DeskSpan sends Wallhaven only your search terms and filters, plus your
  API key if you saved one. Nothing else about you or your PC is sent.
- **Credit.** Every saved wallpaper keeps a link to its Wallhaven page. The images
  belong to their authors, and Wallhaven's terms apply.

If a search doesn't return much, loosen the **Size** filter or untick **Match desk
shape**. Results that would look soft on some of your monitors are marked in orange.

## Command line

```
DeskSpan.exe --detect          list detected monitors
DeskSpan.exe --apply "NAME"    apply a saved wallpaper from the library
DeskSpan.exe --rotate          switch to the next wallpaper in the library
```

## Where your data is stored

Everything is kept in `%LOCALAPPDATA%\DeskSpan\`:

```
profiles\        saved monitor layouts
sets\            cut wallpapers (one image per monitor)
cache\           Wallhaven thumbnails and recent downloads
settings.json    preferences and optional Wallhaven API key
```

To uninstall, delete `DeskSpan.exe`. To remove your saved data too, delete that
folder. If you turned rotation on, turn it off first; otherwise delete the
"DeskSpan rotation" task in Task Scheduler.

## Limitations

- **Flat desks only.** Angled or curved monitors are treated as flat. You can get
  the seams to line up, but there's no perspective correction.
- **Portrait monitors** work when they're rotated 90 degrees in Windows display
  settings.
- **Changing your display settings** (a resolution or arrangement in Windows) means
  you need to calibrate again.
- **Rotation** stops working if you move `DeskSpan.exe` after turning it on. Turn
  rotation off and on again after moving it. If you run another wallpaper changer
  at the same time, they'll keep overriding each other.
- **Large images** can freeze the window for a few seconds while they're cut.
- **Mirrored displays** count as one monitor.

## Building from source

Needs Python 3.10 or newer on Windows.

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\pythonw DeskSpan.pyw                          # run
.\.venv\Scripts\python -m pytest                              # tests
powershell -ExecutionPolicy Bypass -File .\build.ps1          # build dist\DeskSpan.exe
```

Built with Python, PySide6 (Qt 6), Pillow and PyInstaller. Monitor detection and
wallpaper setting use Windows APIs directly, with no extra native dependencies.

```
deskspan/core/   layout model, monitor detection, cutting, wallpaper, library, Wallhaven client
deskspan/ui/     Qt interface: monitors, calibration, Wallhaven browser, crop preview, library
tests/           unit tests
```

## License

[MIT](LICENSE)

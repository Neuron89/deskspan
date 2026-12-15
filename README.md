# DeskSpan

Span one wallpaper cleanly across monitors that do not match.

![One image cut for three mismatched monitors, shown at physical scale](docs/screenshots/overview.png)

Windows' own "Span" setting works in pixels. If your monitors differ in size, pixel
density or position, or simply have bezels between them, objects change size and
lines break at every seam. DeskSpan fixes that by working in inches instead:

1. your desk is modelled as one flat physical canvas,
2. each monitor is placed on it at its true size and position, bezel gaps included,
3. one large image is cut so every monitor shows its piece at true physical scale.

A circle that crosses three screens stays a circle; a horizon runs straight across
the gaps as if the monitors were windows onto one picture behind them.

## How it works

![Monitors tab](docs/screenshots/monitors.png)
*Monitors are detected with their real resolution and physical size, and laid out in inches.*

![Calibration grid](docs/screenshots/calibration.png)
*Calibration: a live grid on every screen; nudge monitors until lines and circles meet across the bezels.*

![Wallhaven browser](docs/screenshots/wallhaven.png)
*Find an image on Wallhaven, already filtered to sizes and shapes that suit your desk.*

![Crop preview](docs/screenshots/crop.png)
*Crop preview: monitor outlines over the image, with the enlargement each monitor would get.*

![Library](docs/screenshots/library.png)
*Library: every cut set with a thumbnail, its source link, one-click apply and optional rotation.*

## What you do

1. **Monitors** - DeskSpan detects every monitor: real pixel resolution and position
   (it is per-monitor DPI aware) and the panel's physical size from its EDID, which
   gives pixels per inch. If a size is missing or wrong, type the diagonal yourself.
2. **Calibrate by eye** - press *Calibrate on screens*. Every monitor shows a
   full-screen grid drawn live from the current layout. Nudge monitors until the
   lines and circles meet across the bezels as seen from your seat.
3. **Save a profile** - so calibration is done once.
4. **Pick an image** - search Wallhaven inside the app (see below) or open your own
   file. The preview shows the desk with monitor outlines over the image. Drag to move the picture, wheel or slider to zoom. A monitor turns red if
   its piece would be enlarged more than 1.3x (it would look soft).
5. **Cut and apply** - one file per monitor at native resolution, set per monitor.
6. **Library** - every cut set is kept with a thumbnail. Double-click to put one on
   the desktop, or turn on rotation to switch all monitors together every N minutes.

## Finding images on Wallhaven

The *Find on Wallhaven* tab searches [wallhaven.cc](https://wallhaven.cc) through its
public API: a search box, quick theme chips, and sorting by top (with a time range),
latest, random or relevance. Results load as a thumbnail grid with each image's
resolution, and more pages load as you scroll.

Results are fitted to your layout automatically. From the active layout DeskSpan
works out the smallest image that keeps every monitor at or below 1.3x enlargement
(canvas size in inches times the densest monitor's pixels per inch divided by 1.3)
and the shape of the canvas, and asks Wallhaven only for images at least that large
(`atleast=`) in nearby shapes (`ratios=`). If that leaves too little to choose from,
relax *Size* (up to 2x, or any size) or untick *Match desk shape*; tiles that would
still be soft on some monitor are marked in orange and say on how many.

Click a tile to see it in the crop preview at once; the full-size file downloads
into DeskSpan's cache in the background, then *Add to library* and *Apply now*
become available. The set remembers the image's Wallhaven page and resolution, and
the library shows them so you can credit or revisit the image.

- **Safe-for-work only.** Every request asks for SFW results and anything else in an
  answer is discarded. There is no setting to change this. Categories (General,
  Anime, People) are yours to tick; General is the default.
- **API key (optional).** You can store a Wallhaven API key; it is kept only in
  `%LOCALAPPDATA%\DeskSpan\settings.json` and sent only to the Wallhaven API.
- **What is sent.** Your search and filter choices, a generic `DeskSpan/<version>`
  User-Agent, and the API key if you stored one. Nothing about you or your PC.
- **Being a good guest.** API calls are kept under Wallhaven's limit of about 45 a
  minute, a "too many requests" answer is retried with increasing waits, and
  thumbnails are cached on disk. Offline, you get a plain message instead of results.
- **Licence.** The images come from Wallhaven and belong to their authors. Wallhaven's
  terms and each image's own licence apply; DeskSpan only downloads what you pick,
  for use as your wallpaper.

## How calibration works

The grid is one drawing on the inch canvas: lines every inch (heavier every five),
numbered rulers along each screen edge, coloured lettered diagonals and circles
placed to cross every seam, and a label per monitor. Each screen shows the part of
that drawing its position and density say it should. When the layout is right, a
diagonal leaving one screen arrives on the next exactly where a ruler laid across
the bezel would put it, and circles look round across the gap.

The starting layout comes from your Windows display arrangement with a 0.6 inch gap
between neighbours. From there:

| Key | Action |
| --- | --- |
| Tab, 1-9, or click a screen | select a monitor |
| Arrow keys | move it 0.05 in (Shift 0.5 in, Ctrl 0.01 in) |
| + / - | picture larger / smaller on that monitor: adjusts its pixels per inch by 0.25 % (Shift 1 %, Ctrl 0.05 %) |
| Ctrl+Z | undo |
| R | reset to how the session started |
| G | re-centre the circles and diagonals on the seams as they are now |
| H | hide or show the control panel |
| Enter | keep the result and close |
| Esc | cancel and close |

The control panel also has a small map of the desk: drag a monitor in it for large
moves. Tips: fix one monitor (usually the main one) and move the others relative
to it; get the gaps right with the rulers and diagonals first, and only touch + / -
if a circle is clearly a different size on one screen. Sit where you normally sit.

## Run from source

Needs Windows 10 or 11 and Python 3.10 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\pythonw DeskSpan.pyw          # or: .\.venv\Scripts\python -m deskspan
```

Command-line actions (no window):

```
python -m deskspan --detect          print the detected monitors
python -m deskspan --apply "NAME"    apply a set from the library
python -m deskspan --rotate          apply the next set (what the rotation task runs)
```

Tests:

```powershell
.\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest
```

## Build the single-file download

```powershell
.\.venv\Scripts\pip install -r requirements-dev.txt
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

This produces `dist\DeskSpan.exe` (about 40 MB): one file, no installer, no console
window, nothing else needed on the target PC. It is unsigned, so Windows SmartScreen
may ask for confirmation the first time.

## Where things are kept

Everything lives under `%LOCALAPPDATA%\DeskSpan\`, never next to the program:

```
profiles\<name>.json     calibrated layouts
sets\<name>\             one JPEG per monitor, preview.jpg, set.json
cache\thumbs, cache\full  Wallhaven thumbnails and the last few full-size downloads
settings.json            last profile, last image folder, rotation interval,
                         Wallhaven categories and optional API key
state.json               which set is on the desktop
last-run.log             result of the last --apply / --rotate
```

A profile is plain JSON: per monitor its pixel size, pixels per inch, position in
inches and the Windows rectangle it was made for.

## Stack, and why

Python 3 + PySide6 (Qt 6) + Pillow, packaged with PyInstaller.

- Qt 6 is per-monitor DPI aware (v2) out of the box and repaints several
  full-screen windows fast enough to follow key presses. The grid windows are placed
  on each monitor's exact pixel rectangle and paint in device pixels, so they are
  correct at 100 / 125 / 150 % scaling.
- Pillow does the cut (Lanczos resampling straight from a floating-point source box).
- PyInstaller turns it into a single exe for people without Python.
- Monitor detection, EDID and the `IDesktopWallpaper` COM calls use only `ctypes` and
  the registry: no admin rights and no extra native dependencies.

Layout:

```
deskspan/core/     no UI imports
  layout.py        Monitor / Layout model, seeding from Windows, profiles
  detect.py        monitor enumeration, EDID parsing
  grid.py          calibration grid as drawing primitives in inches
  grid_pil.py      Pillow renderer for the grid (tests, files)
  cut.py           crop rectangles, upscale check, cutting
  wallpaper.py     IDesktopWallpaper: per-monitor set / get, matched by rectangle
  library.py       cut sets, apply, rotate
  wallhaven.py     Wallhaven API: layout-fit filter maths, parsing, rate limit, cache
  rotation.py      scheduled task for rotation
deskspan/ui/       Qt: main window, calibration screens, Wallhaven browser, crop preview
tests/             unit tests for the maths
```

## How the pieces work

- **Cut.** The image is laid over the canvas at one density, `s` source pixels per
  inch (`s = min(image_w / canvas_w, image_h / canvas_h) / zoom`). Monitor at
  `(x, y)` inches of size `(w, h)` inches takes the source box
  `(ox + x*s, oy + y*s, ox + (x+w)*s, oy + (y+h)*s)` and is resampled to its native
  pixels. Its enlargement is `ppi / s`.
- **Apply.** Files are set through `IDesktopWallpaper::SetWallpaper` per monitor with
  position Fill. Monitors are matched by desktop rectangle, not device path. Windows
  keeps stale paths for monitors that are gone; `GetMonitorRECT` fails on those and
  they are skipped. Monitors that are not part of a set are left alone.
- **Rotation.** Turning it on creates a per-user scheduled task, "DeskSpan rotation",
  that runs `DeskSpan --rotate` every N minutes. The exe is a windowed program (from
  source, `pythonw` is used), so no console flashes. All monitors are switched in
  the same run. Turning it off deletes the task.

## Known limits

- **Flat model.** The desk is treated as one flat, unrolled surface. A monitor that is
  tilted or angled toward you is only approximated: seams can be made to meet, but
  there is no perspective or keystone correction. Curved panels are treated as flat.
- **Rotated monitors.** A monitor used in portrait works if it is rotated by 90
  degrees in Windows display settings: its size is taken from the rotated pixel
  rectangle and the EDID size is swapped to match. This path is covered by a unit
  test but has not been tried on real portrait hardware. A monitor physically
  rotated by any other angle is not supported.
- **Profiles follow the Windows arrangement.** A profile is tied to each monitor's
  resolution and position in Windows display settings. Change those and the profile
  no longer loads (and sets cut for the old arrangement fall back to matching by
  resolution only when that is unambiguous). Re-calibrate after re-arranging.
- **EDID sizes are rounded** by manufacturers (often to the millimetre, sometimes to
  the centimetre), so the seeded pixels per inch can be off by a fraction of a
  percent. Use + / - during calibration or type the diagonal.
- **Mirrored displays** appear as one monitor.
- **Rotation** needs the program to stay where it was when rotation was turned on;
  if you move `DeskSpan.exe`, turn rotation off and on again. The single-file exe
  unpacks itself on each run, so each switch takes a second or two of background
  work. If another wallpaper changer is running, the two will take turns.
- **Cutting** runs on the UI thread; the window is busy for a few seconds with very
  large images. Output is JPEG (quality 95, no chroma subsampling).
- **Wallhaven** results depend on their service and API staying as they are today.
  Very dense or very large desks need very large images, so the strict size filter
  can leave few results; relax it and accept some softness. The fit mark on a tile
  assumes the whole image is used; zooming in on the crop enlarges it further.
- Image formats are whatever Pillow opens by default (JPEG, PNG, BMP, WebP, TIFF).
- Windows only (8 or later for per-monitor wallpaper; developed on Windows 11).

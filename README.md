# DeskSpan

A wallpaper manager and mouse fix for desks with monitors that don't match.

![One image cut for three mismatched monitors](docs/screenshots/overview.png)

When your monitors differ in size, resolution or pixel density, Windows and macOS both
get two things wrong, because they work in pixels instead of real distances:

- **Spanned wallpapers break at every seam.** Things change size from one screen to
  the next and lines don't line up.
- **The mouse jumps.** Move the cursor off one screen half way up its edge and it
  arrives somewhere else on the next.

DeskSpan measures your desk in real inches, bezel gaps included. It then cuts
wallpapers so each screen shows exactly the part that would be behind it, and moves
the cursor to the point that is physically across the gap. The same layout fixes both.

It's also a full wallpaper manager: a library with favourites and tags, different
images per monitor, generated gradients and patterns, a full set of photo adjustments,
automatic rotation with time-of-day and sunrise/sunset schedules, and fresh images
from Wallhaven, Unsplash, Pexels, Wikimedia Commons, NASA, two museums' open
collections, Lorem Picsum and Bing, all searched at once.

## Download

| | |
| --- | --- |
| **Windows 10/11** | [DeskSpan.exe](https://github.com/Neuron89/deskspan/releases/latest/download/DeskSpan.exe) |
| **Mac with Apple silicon** (M1 and later) | [DeskSpan-macOS-apple-silicon.zip](https://github.com/Neuron89/deskspan/releases/latest/download/DeskSpan-macOS-apple-silicon.zip) |
| **Mac with Intel** | [DeskSpan-macOS-intel.zip](https://github.com/Neuron89/deskspan/releases/latest/download/DeskSpan-macOS-intel.zip) |

**Windows:** a single portable file with no installer and no admin rights. Put it
somewhere permanent (for example `%LOCALAPPDATA%\Programs\DeskSpan\`) and run it. It
isn't code-signed, so SmartScreen may warn you the first time: click **More info**,
then **Run anyway**.

**Mac:** unzip and drag **DeskSpan** to Applications. It isn't notarised by Apple, so
macOS blocks it the first time:

1. Open DeskSpan. macOS says it can't check it for malicious software; click **Done**.
2. Open **System Settings > Privacy & Security**, scroll down to the message about
   DeskSpan and click **Open Anyway**, then confirm with your password.

You only need to do this once. (On macOS 14 and earlier you can instead right-click
DeskSpan and choose **Open**.) If macOS says the app is damaged, run
`xattr -dr com.apple.quarantine /Applications/DeskSpan.app` in Terminal.

DeskSpan runs in the notification area (Windows) or the menu bar (Mac). Closing the
window keeps it running there, so rotation and the mouse fix keep working. To stop
it, right-click the icon and choose **Quit**.

### Updates

From version 0.3, DeskSpan updates itself. It checks GitHub for a new release shortly
after it starts and once a day after that. When one is out, a notification appears and
the **Check for updates** button at the bottom right of the window changes to
**Update to x.y.z**. You can also click **Check for updates**, in the window or the tray
menu, at any time.

On Windows, DeskSpan downloads the new exe, checks it against the SHA-256 that GitHub
publishes for it, puts it in place of the old one and restarts. Your wallpapers and
settings are kept. On a Mac, it opens the download page for you. Only the version check
and the download are sent to GitHub; nothing about you or your PC is.

Versions 0.2.1 and earlier can't update themselves: download 0.3 or later once by hand.

## Quick start

### 1. Measure your desk once

![Monitors tab](docs/screenshots/monitors.png)

On the **Monitors** tab, DeskSpan shows each monitor's resolution and physical size.
If a size looks wrong, type in the correct diagonal.

Then click **Calibrate on screens**. Each monitor shows a full-screen grid. Move the
monitors (see the keys below) until the lines and circles meet across the bezels as
you see them from your chair. Press **Enter**, then **Save as...** to keep it as a
profile.

![Calibration grid](docs/screenshots/calibration.png)

### 2. Make wallpapers

On the **Create** tab, choose what to make:

- **Span one image across all monitors.** Drag the picture to position it and use the
  mouse wheel to zoom. A monitor outline turns red if its section would be stretched
  enough to look soft.
- **A different image on each monitor.** Pick an image per screen and choose how it
  fits: fill, fit with a border colour, fit with a blurred copy of the picture behind
  it, stretch, centre or tile.
- **The same image on each monitor**, fitted to each screen's shape.
- **Colours and patterns:** a solid colour, a linear gradient at any angle, a radial
  gradient, aurora (soft colour blobs) or a noise texture, with two or three colours
  and ready-made presets. **Shuffle** makes a new aurora or noise arrangement.
  Patterns run across the whole physical desk, so they continue smoothly from one
  screen to the next.

Any of them can be adjusted: brightness, contrast, saturation, warmth, blur, sharpen,
a colour tint, black and white, mirror, a vignette and film grain. The vignette and
grain are laid over the whole desk, so they stay seamless across monitors. Give the
wallpaper a name and tags, then click **Apply now** or **Add to library**.

![Crop preview](docs/screenshots/crop.png)

### 3. Find images

![Find images](docs/screenshots/wallhaven.png)

The **Find images** tab looks for pictures online. You don't have to choose where:
it starts on **All sources**, which sends your search to every site below that can
search, all at once, and mixes the answers (each tile says where it came from). A
site that is slow or down is simply left out. To look at one site alone, pick it
from the list at the top left:

| Source | Account needed | What you get |
| --- | --- | --- |
| All sources | No | One search across every site below that can search |
| [Wallhaven](https://wallhaven.cc) | No (an API key is optional) | Search, with sorting and categories |
| [Unsplash](https://unsplash.com) | A free access key | Search, or a random selection |
| [Pexels](https://www.pexels.com) | A free API key | Search, or their curated photos |
| [Wikimedia Commons](https://commons.wikimedia.org) | No | Search millions of freely licensed files |
| [NASA](https://images.nasa.gov) | No | Search NASA's image library |
| [Art Institute of Chicago](https://www.artic.edu/collection) | No | Public-domain art, up to 3000 pixels wide |
| [Cleveland Museum of Art](https://www.clevelandart.org/open-access) | No | Open-access art |
| [Lorem Picsum](https://picsum.photos) | No | A long list of Unsplash photos to scroll through |
| Bing | No | Bing's images of the day from the last two weeks |

Type what you're after, or click one of the quick ideas under the search box
(cyberpunk, sci-fi, fantasy, landscape, ocean, cars, motorcycles, synthwave, lofi
and more). Results are filtered to images big enough and the right shape for your
desk. Click one to use it for whatever you're making on the Create tab. In
per-monitor mode it goes to the selected monitor.

Unsplash and Pexels join the all-sources search once they have a key: click
**Add Unsplash / Pexels (free key)...** and paste a key from
[Unsplash](https://unsplash.com/oauth/applications) or
[Pexels](https://www.pexels.com/api/). Both are free. With no search words, All
sources shows Wallhaven's current top wallpapers and the museums' collections.

### Desktop (Windows)

The **Desktop** tab looks after the rest of the desktop:

- **Taskbar per monitor.** Each monitor's taskbar can be always there, hidden until
  the mouse goes to its edge, or never shown: for example the main screen's always
  there and the others out of the way. Windows has no setting for this, so DeskSpan
  does it while it is running and puts every taskbar back when you quit. Windows
  still keeps the strip free where a taskbar is hidden, so maximised windows stop
  short of it. Windows' own auto-hide frees the strip, but hides every taskbar.
- **Desktop icons.** Show or hide them, and **Remember where the icons are** so
  **Put the icons back** can undo the shuffle Windows does when monitors change. It
  can also put them back by itself after monitors are plugged in or rearranged.
  Positions are kept per monitor arrangement.
- **Light and dark.** Switch apps and the taskbar between light and dark, turn
  transparency on or off, or let DeskSpan go dark by itself between two times.
- **Screen saver.** After a time without input, DeskSpan shows your library as a
  slideshow in which each monitor shows its own part of the picture, so it lines up
  across the screens exactly as the wallpaper does. Any key, click or mouse movement
  ends it. It waits while a full-screen game, video or presentation is on. It runs
  inside DeskSpan (nothing is installed in Windows) and does not lock the PC.

### 4. Organise the library

![Library](docs/screenshots/library.png)

Everything you make is saved in the **Library**:

- **Search** by name, tag or source, filter by favourites or tag, and sort by name,
  newest, or recently used.
- **Double-click** a wallpaper to put it on the desktop. **Previous** goes back.
  A wallpaper made for other monitors (at another desk, or before you added a
  screen) still works: DeskSpan fits it to the monitors you have now, cutting the
  original picture again at true scale when it still has it, and says **Fitted to
  this screen setup**.
- **Favourite**, **tag**, **rename** or **delete** several wallpapers at once (select
  with Ctrl or Shift).
- **Edit** opens a wallpaper on the Create tab with the choices it was made with, so
  you can re-crop or re-adjust it.
- **Import folder** turns every image in a folder into a wallpaper in one go.

Right-click a wallpaper for more, including opening the page its picture came from.

### 5. Rotate automatically

On the **Rotation** tab:

- Change the wallpaper every few minutes, hours or days.
- Choose from all wallpapers, favourites, a tag, **New from Wallhaven**, **Bing image
  of the day**, **NASA picture of the day** or **Wikimedia Commons picture of the day**.
  Wallpapers made for other monitors are included and fitted to yours.
- Shuffle (every wallpaper once before any repeats) or go in order.
- **Time of day:** use different wallpapers at different times, for example tag
  `day` from 07:00 and `night` from sunset. Sunrise and sunset are worked out on your
  computer from the location you enter; nothing is looked up online.
- **New from Wallhaven** fetches an image you haven't had before for a saved search,
  cuts it for your desk and adds it to the library. Older automatic ones are cleaned
  up; favourites are always kept.
- **Picture of the day** from Bing, NASA or Wikimedia Commons is fetched once a day. It's spanned across
  the desk when it's big enough, otherwise shown whole on each monitor over a blurred
  copy of itself. No account is needed.

Turn on **Start DeskSpan when I sign in** so rotation and the mouse fix are always on.

The tray or menu bar icon has **Next**, **Previous**, **Favourite this wallpaper**,
**Open image source**, and switches for rotation and the mouse fix.

### 6. Fix the mouse

The mouse fix is on from the start. The cursor moves from screen to screen in a
straight line, as if the screens were one surface with gaps for the bezels. To turn
it off, untick **Fix the mouse between monitors** on the **Mouse** tab (or use the
switch in the tray menu); it stays off until you turn it back on.

- **When nothing is directly across**, for example past the corner of a smaller
  screen, the cursor can either jump to the nearest point of the next monitor or
  stop at the edge.
- **Hold Ctrl** to cross the normal way.
- Pointer speed is not changed. Pens, tablets, remote desktop and automation tools
  are left alone.
- If **LittleBigMouse** is running, quit it first; the two would fight over the cursor.
- **On a Mac**, the mouse fix needs the Accessibility permission (System Settings >
  Privacy & Security > Accessibility). The Mac version is new; please
  [report](https://github.com/Neuron89/deskspan/issues) how it behaves.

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

## Image sources

- **Safe-for-work only.** DeskSpan only requests and shows SFW results from
  Wallhaven, and this can't be turned off; you choose the categories (General, Anime,
  People). Unsplash is always asked for its strictest safe-search. Pexels, Lorem
  Picsum, Bing, NASA and Wikimedia's picture of the day publish curated pictures only.
  Wikimedia Commons search and the two museums have no safe-search setting: they are
  encyclopaedic and museum collections, and can include nudity in art or photographs.
- **API keys.** A Wallhaven API key is optional; Unsplash and Pexels need a free key.
  Keys are stored only on your computer, and each is sent only to its own site.
- **Privacy.** DeskSpan sends each site only your search words and filters, plus
  your key for that site if you saved one. Nothing else about you or your computer
  is sent. The daily pictures come from Bing's, NASA's and Wikimedia's public
  addresses, with nothing about you sent at all.
- **Credit.** Every saved wallpaper keeps a link to the page it came from, and the
  Find tab shows the photographer where the site names one. When you use an Unsplash
  photo, DeskSpan tells Unsplash it was downloaded, as their rules ask. The images
  belong to their authors, and each site's terms apply.

## Command line

```
DeskSpan --next              switch to the next wallpaper using the rotation settings
DeskSpan --previous          go back to the previous wallpaper
DeskSpan --apply "NAME"      apply a wallpaper from the library
DeskSpan --detect            list detected monitors
DeskSpan --tray              start in the tray / menu bar without opening the window
```

On a Mac the program is `/Applications/DeskSpan.app/Contents/MacOS/DeskSpan`.

## Where your data is stored

| | |
| --- | --- |
| Windows | `%LOCALAPPDATA%\DeskSpan\` |
| Mac | `~/Library/Application Support/DeskSpan/` |

```
profiles/        saved monitor layouts
sets/            wallpapers (one image per monitor, a preview, how it was made, and copies fitted to other monitors)
cache/           thumbnails and recent downloads
update/          a new version while it downloads (removed after the update)
settings.json    preferences, rotation settings, API keys for the image sites
```

To uninstall, quit DeskSpan from its icon, turn off **Start DeskSpan when I sign in**
first if you turned it on, and delete the program. To remove your wallpapers and
settings too, delete the data folder.

## Limitations

- **Flat desks only.** Angled or curved monitors are treated as flat. You can get
  the seams to line up, but there's no perspective correction.
- **Portrait monitors** work when they're rotated in the system's display settings.
- **Changing your display arrangement** (a resolution or position in display
  settings) means you need to calibrate again. Wallpapers made for the old
  arrangement are fitted to the new one when they're applied. The fitted copy is
  kept in the wallpaper's folder, so it's quick the next time.
- **macOS Spaces:** macOS sets wallpapers for the current Space only.
- **Large images** can freeze the window for a few seconds while they're cut.
- **Mirrored displays** count as one monitor.

## Building from source

Needs Python 3.10 or newer.

**Windows**

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\pythonw DeskSpan.pyw                          # run
.\.venv\Scripts\python -m pytest                              # tests
powershell -ExecutionPolicy Bypass -File .\build.ps1          # build dist\DeskSpan.exe
```

**Mac**

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python DeskSpan.pyw                                 # run
.venv/bin/python -m pytest                                    # tests
./build_mac.sh                                                # build dist/DeskSpan.app and a zip
```

Every push is tested and built on Windows and both kinds of Mac by GitHub Actions,
and tagged versions are attached to the release automatically.

Built with Python, PySide6 (Qt 6), Pillow and PyInstaller. On Windows, monitor
detection, wallpapers and the mouse hook use Windows APIs directly through `ctypes`.
On a Mac they use CoreGraphics, AppKit and a Quartz event tap through PyObjC.

```
deskspan/core/   layout, detection, cutting and composing, library, rotation, image sites, mouse routing
deskspan/ui/     Qt interface: library, create, find images, rotation, monitors and calibration, mouse
tests/           unit tests
```

## License

[MIT](LICENSE)

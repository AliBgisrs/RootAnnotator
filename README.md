# RootAnnotator

A small tool for drawing segmentation masks by hand, made for photographs of washed plant roots.
You paint over the roots with a hard-edged pencil, and the tool writes a black-and-white mask of the same size as
the picture. It was written to produce manually annotated reference masks for checking automatic root segmentation.

- Runs on your own computer; nothing is uploaded.
- Needs only Python 3. There is nothing else to install.
- Saves by itself every 30 seconds.
- Measures the time spent on each picture.
- Hand drawing only: no color selection, no filling, no automatic tool. A reference mask should not copy the
  mistakes of the method it is meant to judge.

## Quick start (Windows)

1. Download this repository (green **Code** button, then **Download ZIP**) and unpack it.
2. Make a folder named `images` next to `Start annotation.bat` and put your pictures into it (PNG or JPEG).
3. Double-click **`Start annotation.bat`**. A black window opens, and then the drawing page opens in your browser.
4. Type your initials and draw.

Keep the black window open while you work. To stop, close the browser page and then the black window. The next
time you start, the tool continues where you stopped.

If the black window says that Python was not found, install Python 3 from [python.org](https://www.python.org/downloads/)
(tick "Add python.exe to PATH" during the installation) and start again.

### Other systems

```
python app/annotate_server.py
```

Options: `--data FOLDER` (the folder that holds `images`, default: the folder above `app`), `--port 8765`,
`--no-browser`.

## Drawing

| You want to | Do this |
|---|---|
| Draw | hold the left mouse button and move |
| Erase | hold the right mouse button and move |
| Zoom | turn the mouse wheel |
| Move the picture | hold Space and drag, or drag with the middle button |
| Straight line | Shift + click: a line from the end of the last stroke |
| Undo, redo | Ctrl + Z, Ctrl + Y |
| Thinner or wider pencil | `[` and `]`, or the slider (1 to 25 pixels) |
| Look under your drawing | H |
| Fit, 100 %, 400 % | F, 1, 4 |
| Finish a picture | **Finished ✓ next picture** |

A small overview appears in the corner when the picture is larger than the window; click it to jump.
The color and transparency of the drawing on screen can be changed and do not affect the saved mask.
The page uses pointer events, so a pen tablet should behave like a mouse; this has not been tested.

## What is saved

| File | Content |
|---|---|
| `masks/<name>.png` | the mask: 8-bit, one channel, same size as the picture, 0 = background, 255 = drawn |
| `time_log.csv` | per picture: date, minutes of active drawing, initials, notes, status |
| `progress.json` | the same information in the form the tool reads when it starts again |
| `backups/` | the previous version of a mask, kept once per session (the newest five per picture) |

The mask is saved every 30 seconds while there are changes, when you finish a picture, when you open another
picture, and when the browser window loses focus. The top bar shows "All changes saved", a countdown to the next
save, or a red warning if saving failed (for example because the black window was closed). While a save has
failed, the tool does not let you leave the picture, so no drawing is lost silently.

Time is counted only while the page is visible and there was mouse or keyboard activity in the last minute.

## Details

- The pencil is binary: a pixel is either drawn or not. There is no soft edge and no anti-aliasing, so the mask
  has exactly the width that was painted.
- Pictures are shown in name order. To fix another order, put a text file `order.txt` with one picture name per
  line (without the file ending) next to the `images` folder.
- A JPEG that carries a rotation tag is shown unrotated, so that the mask lines up with the stored pixel grid.
- Pictures up to 40 megapixels are accepted. On the test computer a 24-megapixel photograph opened and saved in
  about 0.2 seconds each.
- The tool listens only on this computer (127.0.0.1) and refuses requests that come from other web pages.
- Tested in a Chromium-based browser on Windows 11 with Python 3.14.

## License

MIT. See [LICENSE](LICENSE).

## Files

```
Start annotation.bat      starts the tool on Windows
app/annotate_server.py    the local server (Python standard library only)
app/index.html            the drawing page
```

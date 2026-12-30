# facet-merge

Merges the exposure brackets and panoramas that [Facet](https://github.com/ncoevoet/facet) found in your library into
new photos. It is an add-on: Facet stays a gallery and only says which sets exist, all work on photos happens here.

- **Brackets** become one photo with detail in the shadows and the highlights. What moved between the frames shows once.
- **Panoramas** are joined, their exposure and colours evened out, and cropped to a straight edge.
- **HDR panoramas** get both: every position is merged first, then all positions are joined.

A local page shows a quick preview of each set. You choose what is merged at full size.

**Your originals are only read.** Every program works on copies, and a merged photo never replaces a file.

## What you need

| Program | For | Linux | Windows and macOS |
|---|---|---|---|
| [Facet](https://github.com/ncoevoet/facet) 1.37.0 or later, with add-ons switched on | your sets | its README | the same |
| [uv](https://docs.astral.sh/uv/), which also gets Python | facet-merge itself | the uv page | the uv page |
| [Hugin](https://hugin.sourceforge.io/download/) | aligning, joining, merging | `hugin-tools`, `enblend`, `enfuse` | the Hugin download has all of them |
| [ExifTool](https://exiftool.org/) | date, camera and place | `libimage-exiftool-perl` (Debian, Ubuntu) | the ExifTool page |
| [darktable](https://www.darktable.org/install/) (optional) | developing RAW files | `darktable` | the darktable page |

facet-merge can run on another computer than Facet, as long as it reaches the photo files.

## Install

Download the `.whl` file of the [latest release](https://github.com/ncoevoet/facet-merge/releases/latest), then:

```bash
uv tool install ./facet_merge-<version>-py3-none-any.whl
```

For an update, do the same with the newer file. To run it from the source instead, see [Development](#development).

## Connect it to Facet

1. Copy [`addon.json`](addon.json) to `addons/facet-merge/addon.json` in the folder of Facet's database. Do this again
   after an update of facet-merge.
2. Switch add-ons on in Facet's `scoring_config.json`: `"addons": {"enabled": true}`, then restart Facet.
3. Open **Add-ons** in the user menu of Facet 1.38.0 or later and press **Create token** at facet-merge. Facet asks you to
   unlock editing first, because the add-on tells it what a merged photo was made from. That and reading is all the token
   allows. For Facet 1.37.0, its
   [add-ons guide](https://github.com/ncoevoet/facet/blob/master/docs/ADDONS.md#install-an-add-on) has the commands.
4. Store the token, then look whether everything is in order:

   ```bash
   facet-merge token
   facet-merge check
   ```

`check` also says where the settings file is. It is made the first time you use any command.

To keep the token out of files, set it as `FACET_MERGE_TOKEN` in the environment instead. That one is used when both are
there.

## Use it

```bash
facet-merge serve
```

This opens a page that only this computer can reach. Each set shows one frame until its preview is made, which happens
as you scroll. **Merge** makes the full-size photo. You can queue several sets; they are merged one at a time, and the
list in the corner shows how far they are. Removing a merge from that list keeps its photo.

From Facet 1.38.0 on, **Open in…** on a photo opens this page with the set of that photo alone, while `facet-merge serve`
runs. It works with every frame and with the merged photo; with `save_to`, only with the newest one of a set. **Show all
sets** brings the others back. When you start the page with another `--port`, write that port into `"page"` in the
`addon.json` you copied. If Facet runs on another computer, open Facet on the one that runs facet-merge.

Click a picture to see it large. The mouse wheel or two fingers zoom, dragging moves the picture, and a double-click
switches between the whole picture and its real pixels. Keys: `+`, `-`, `0` (whole picture), `1` (real pixels), arrows,
`Esc`.

The page speaks the nine languages of Facet. Opened from Facet, it uses the language chosen there. It also does when you
open it yourself, and follows a change in Facet while it is open, if Facet runs on this computer and `facet_url` has the
host name you open Facet with: `localhost` and `127.0.0.1` are two different ones to a browser. Otherwise the page uses
the language of the browser. The language button at the top right changes it, and Facet's page follows when it is loaded
again, if both have the same host name. Commands and the messages of other programs stay in English.

Merged photos go beside the photos they were made from, or into the folder set as `save_to` (the page says which). A
button on each merged set copies the path of its photo.

facet-merge tells Facet about each photo it saved beside its frames. The photo page in Facet then shows which photos it
was made from, and Facet does not take it for a copy of them. Facet scans the new photo at once when
`viewer.features.show_scan_button` is on in its settings, `viewer.path_mapping` is not set, and the owner of the token may
start scans (with user accounts: a superadmin). Otherwise the photo shows after Facet's next scan. A Facet that is busy or away is told later: every 30 seconds while the
page runs, or at the end of the next `facet-merge merge --apply`. Photos in a `save_to` folder are not linked, and Facet
shows them only when it scans that folder.

Without the page:

```bash
facet-merge merge --kind panorama --path-prefix "/photos/2025"          # only lists the sets
facet-merge merge --kind panorama --path-prefix "/photos/2025" --apply  # merges them
```

Sets that are merged already are left out, unless you add `--again`. More options: `--limit`, `--format`. When Facet is
busy or away at the end, the command waits up to 10 minutes to tell it about the last photos.

## Settings

`settings.toml` is in `~/.config/facet-merge` (Linux), `%APPDATA%\facet-merge` (Windows) or
`~/Library/Application Support/facet-merge` (macOS).

| Setting | Default | Meaning |
|---|---|---|
| `facet_url` | `http://localhost:5000` | where Facet runs |
| `format` | `jpeg` | `tiff` keeps 16 bits per colour, in files of several hundred MB |
| `developer` | `auto` | what develops RAW files: darktable when it is installed, else the built-in converter; or `darktable`, `rawpy` |
| `save_to` | empty | folder for merged photos; empty means beside the photos they were made from |
| `[folders]` | none | needed when Facet names your photos differently than this computer |
| `[programs]` | none | full path of a program that is not found by itself |

An example for Facet on a NAS and facet-merge on Windows:

```toml
[folders]
'/photos' = 'Z:\Photos'
```

And for a library that was scanned on Windows, with facet-merge on Linux:

```toml
[folders]
'\\nas\photos' = '/mnt/photos'
```

## How a merge is made

1. Each frame is copied to a work folder. A RAW file is used when there is one, also when Facet shows the JPEG beside it.
2. RAW files are developed alike, so that the joins do not show. darktable uses the edit of the frame with the most
   steps, without the steps that belong to one photo (crop, retouching). Your sidecar files are read, never written.
3. Brackets are aligned, and what moved is taken from the middle exposure. Panoramas are aligned and joined by Hugin.
   In an HDR panorama, frames that repeat one direction at other exposures are merged first. A group at the
   start or the end that is not complete is left out, unless it has its middle exposure.
4. The photo is named after the frame that stands for the set in Facet's gallery: `<frame>_hdr.jpg` or
   `<frame>_pano.jpg`. It gets the capture date Facet shows for that frame, and its camera, lens and place. A name that
   is taken gets `-2`.

A result has at most 170 megapixels and 65,000 pixels a side; a larger panorama is made smaller.

## Limits

- HEIC and JPEG XL frames without a RAW beside them are not supported yet.
- A panorama whose frames do not fit together well is refused, instead of saving a broken picture.
- Ghosts are only removed from brackets, not from panoramas.
- The work folder needs about 0.6 GB for each frame while a merge runs.

## Files it keeps

| Folder | Linux | Windows | macOS |
|---|---|---|---|
| Settings, token, and `merges/`: a note on each merged set, so that it is not merged twice, and in `merges/untold/` on each photo Facet has to hear of | `~/.config/facet-merge` | `%APPDATA%\facet-merge` | `~/Library/Application Support/facet-merge` |
| Cache: previews, copies for the page, work folders | `~/.cache/facet-merge/cache` | `%LOCALAPPDATA%\facet-merge\cache` | `~/Library/Caches/facet-merge/cache` |

When a merge fails, the output of all programs is in `logs` in the cache folder. What belongs to a set that Facet no
longer has is removed after 30 days. You can delete the whole cache folder while facet-merge is not running.

## Development

The server is Python (FastAPI), the page is Angular, and both follow the code rules of Facet.
[CONTRIBUTING.md](CONTRIBUTING.md) says how to set it up and which checks to run.

`uv build` packs the server and the built page into one `.whl` file.

## License

[MIT](LICENSE). The page contains Angular (MIT), RxJS (Apache-2.0) and Google's Material Icons (Apache-2.0). Hugin, enblend, enfuse, ExifTool and darktable are separate programs with their own licenses.

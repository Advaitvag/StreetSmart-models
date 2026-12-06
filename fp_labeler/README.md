# StreetSmart False-Positive Labeler

Self-contained web tool for classifying Stage-1 false positives cleanly across **Advait**, **Raihan**, and **Sahil**.

## Split & Levels

- **5,855 false-positive proposals** across **3,694 disjoint source images** (zero overlap across people).
- Each person owns an equal share (**1,951–1,952 boxes each**):
  - **Level 1 (`conf >= 0.10`)**: `753` boxes each *(unlocked immediately)*
  - **Level 2 (`0.05 – 0.10`)**: `402` boxes each *(unlocks when your Level 1 reaches 100%)*
  - **Level 3 (`0.02 – 0.05`)**: `796–797` boxes each *(unlocks when your Level 2 reaches 100%)*

## Duplicates removed (2026-12-05)

The first version (9,423 boxes) showed many objects more than once. `build_manifest.py` now
removes duplicates with `dedupe.py` before splitting, keeping only the highest-confidence box
of each object:

- **Same image:** a box is a duplicate if it overlaps a kept box with IoU ≥ 0.1, or if at least
  half of the smaller box lies inside the other (3,354 removed).
- **Near-identical frames** (image fingerprint within 22 of 256 bits, mirrored copies included,
  e.g. a dashcam stopped at a light, or a re-posted photo): a box is a duplicate if it sits at
  the same place (IoU ≥ 0.5) as a kept box (214 removed).

The thresholds were chosen by looking at sample pairs in each overlap band. Boxes that only
touch (IoU < 0.1 and less than half inside) are treated as different objects; 117 such pairs remain.

`duplicates.json` maps every removed proposal id to the kept id it duplicates, so a label can
be copied to its duplicates when the labels are used for training. Kept proposals have the same
ids as before. The previous manifest is at `backup/manifest_v1_with_duplicates.json` (also in git
history). Re-running `python3 fp_labeler/build_manifest.py` reproduces both files.

## Labels

23 labels, grouped on screen by meaning. Shortcut keys follow the on-screen order:

| Key | Label | Key | Label | Key | Label |
|---|---|---|---|---|---|
| `1` | Pothole | `0` | Speed Bump | `O` | Dirt |
| `2` | Degraded Road | `Q` | Bridge Joint | `P` | Trash |
| `3` | Crack | `W` | Road Partition (median / divider) | `A` | Clean Road |
| `4` | Repaired Crack (sealed / tar-filled) | `E` | Shadow | `S` | Off-Road (anything not road: also snow, sky, trees, poles, streetlights, car hood/parts, windshield or hood reflections) |
| `5` | Repair Patch | `R` | Sun Spot (bright sunlight patch inside shade, "reverse shadow") | `D` | Unclear |
| `6` | Manhole Cover | `T` | Wet Spot | `F` | Other (type what it is) |
| `7` | Drain | `Y` | Dry Patch (dry spot between wet areas) | | |
| `8` | Road Marking | `I` | Tire Mark | | |
| `9` | Raised Lane Marker | | | | |

Speed Bump, Bridge Joint, Road Partition, Dry Patch, Tire Mark and Unclear were added on
2026-12-06 from the "Other" texts in Advait's Level 1 labels; those labels were moved to the new
ids, and snow, car parts, reflections, sky, tree branches, pole bases and streetlights to Off-Road.
The keys after `9` changed at the same time. Backups and per-label logs: `backup/advait_before_*_2026-12-06.json`,
`backup/relabel_*_2026-12-06.json`.

Labels are defined in `build_manifest.py` (`LABELS`); each has a `key` field.

## Running the Website

From the repository root (`/home/ad/potholes`):

```bash
python3 fp_labeler/server.py
```

Then open **http://127.0.0.1:8765** in your browser.

- **Sharing over LAN / Tailscale** (so teammates without local `datasets/` can open it or proxy images):

```bash
python3 fp_labeler/server.py --host 0.0.0.0 --port 8765
```

- Or if a teammate runs `server.py` locally without `datasets/`, point `--media-url` at the host machine while saving annotations locally to their own JSON file:

```bash
python3 fp_labeler/server.py --media-url http://<host-ip>:8765
```

## Git Sync Between Teammates

Each person's progress is stored in a separate file inside `fp_labeler/annotations/`:
- `fp_labeler/annotations/advait.json`
- `fp_labeler/annotations/raihan.json`
- `fp_labeler/annotations/sahil.json`

To share your progress:
```bash
git add fp_labeler/annotations
git commit -m "Label progress (<your name>)"
git push
```

After running `git pull`, click **Sync from Disk** on the start screen to reload everyone's latest counts and unlock status without restarting the server.

## Keybinds

| Key | Action |
|---|---|
| `↑` `↓` `←` `→` | Move between labels |
| `Enter` / `Space` | Confirm highlighted label & advance |
| `1`–`9`, `0`, `Q` `W` `E` `R` `T` `Y` `I` `O` `P` `A` `S` `D` `F` `G` `H` `J` `K` | Quick-pick label, in on-screen order (key shown on each button) |
| `[` / `]` | Previous / Next image |
| `U` | Jump to next unlabeled item |
| `Backspace` / `Delete` | Clear the saved label (also the **Clear label** button) |
| `B` | Toggle bounding box overlay |
| `Z` | Cycle closeup zoom (`2.2×` / `3.2×` / `1.5×`) |
| `Esc` | Exit `"Other"` text box / Return to start screen |

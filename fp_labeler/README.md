# StreetSmart False-Positive Labeler

Self-contained web tool for classifying Stage-1 false positives cleanly across **Advait**, **Raihan**, and **Sahil**.

## Split & Levels

- **9,423 non-duplicate false-positive proposals** across **3,794 disjoint source images** (zero overlap across people).
- Each person owns an exact equal share (**3,141 boxes each**):
  - **Level 1 (`conf >= 0.10`)**: `890` boxes each *(unlocked immediately)*
  - **Level 2 (`0.05 – 0.10`)**: `653` boxes each *(unlocks when your Level 1 reaches 100%)*
  - **Level 3 (`0.02 – 0.05`)**: `1,598` boxes each *(unlocks when your Level 2 reaches 100%)*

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
| `1`–`9`, `0` | Quick-pick label |
| `[` / `]` | Previous / Next image |
| `U` | Jump to next unlabeled item |
| `B` | Toggle bounding box overlay |
| `Z` | Cycle closeup zoom (`2.2×` / `3.2×` / `1.5×`) |
| `Esc` | Exit `"Other"` text box / Return to start screen |

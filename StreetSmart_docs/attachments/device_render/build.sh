#!/bin/bash
# Rebuilds every output in out/ and web/ from build_scene.py. Needs Blender 5.x (GPU optional) and ffmpeg.
#   ./build.sh            stills + animation + videos + GLB + .blend
#   ./build.sh stills     only the still renders
#   ./build.sh video      only the animation frames and the videos
#   ./build.sh encode     only the videos and the web viewer's frames, from the frames already in out/frames
#   ./build.sh glb        only the GLB
# Each Blender run goes in its own capped user unit: a whole-video render in the terminal's cgroup can get the
# terminal killed by systemd-oomd on this 14 GB machine.
set -euo pipefail
cd "$(dirname "$0")"
OUT="$PWD/out"
WEB="$PWD/web"
mkdir -p "$OUT"
what="${1:-all}"
BG="0x0D0F12"   # brand ink, from StreetSmart_logo.png (also web/index.html --ground)

blend() {  # blend <log name> <args...>
    local log="$OUT/$1.log"; shift
    systemd-run --user --wait --collect --quiet -p MemoryMax=6G --working-directory="$PWD" \
        /bin/bash -c "exec blender -b --factory-startup --python build_scene.py -- $* > '$log' 2>&1"
    if grep -q -E "Traceback|Error:" "$log"; then echo "Blender failed, see $log"; exit 1; fi
}

if [[ $what == all || $what == stills ]]; then
    for shot in hero front back top exploded exploded_side internals; do
        blend "still_$shot" --mode still --shot "$shot" --samples 256 --out "$OUT"
        # transparent PNG for the web, plus a copy on the brand background
        magick "$OUT/$shot.png" -background "#${BG#0x}" -flatten -quality 92 "$OUT/${shot}_dark.jpg"
        echo "still: $shot"
    done
fi

if [[ $what == all || $what == video ]]; then
    rm -rf "$OUT/frames"
    blend anim --mode anim --samples 128 --out "$OUT"
fi

if [[ $what == all || $what == video || $what == encode ]]; then
    n=$(ls "$OUT"/frames/f_*.png | wc -l)
    # forward + backward = a seamless ping-pong loop (frames 1..n then n-1..2)
    loop="$OUT/frames/loop"; mkdir -p "$loop"; k=0
    for i in $(seq 1 "$n") $(seq $((n - 1)) -1 2); do
        k=$((k + 1)); ln -sf "../$(printf 'f_%04d.png' "$i")" "$loop/$(printf 'l_%04d.png' "$k")"
    done
    mp4() {  # mp4 <input pattern> <out> ; flattened on the brand background, BT.709, keyframe every 10 frames
        # composite in RGB: lavfi's colour source is BT.601 YUV and would shift the background off #0D0F12
        ffmpeg -loglevel error -y -f lavfi -i "color=c=$BG:s=1920x1080:r=30,format=gbrp" -framerate 30 -i "$1" \
            -filter_complex "[1]format=gbrap[fg];[0][fg]overlay=shortest=1:format=gbrp,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p" \
            -c:v libx264 -preset slow -crf 18 -g 10 -colorspace bt709 -color_primaries bt709 -color_trc bt709 \
            -movflags +faststart "$2"
    }
    webm() {  # webm <input pattern> <out> ; VP9 with alpha, so it sits on any page background
        ffmpeg -loglevel error -y -framerate 30 -i "$1" -c:v libvpx-vp9 -pix_fmt yuva420p -b:v 0 -crf 30 \
            -row-mt 1 -auto-alt-ref 0 -g 10 "$2"
    }
    mp4 "$OUT/frames/f_%04d.png" "$OUT/explode.mp4"
    mp4 "$loop/l_%04d.png" "$OUT/explode_loop.mp4"
    webm "$OUT/frames/f_%04d.png" "$OUT/explode.webm"
    webm "$loop/l_%04d.png" "$OUT/explode_loop.webm"
    echo "videos: $(cd "$OUT" && ls explode*.mp4 explode*.webm | tr '\n' ' ')"
    # the web viewer plays these frames, flattened onto the page colour: the floor's soft alpha made WebP with
    # transparency about 3x larger. They decode one level off #0D0F12, which doesn't show. For another page
    # colour, change BG here and --ground in web/index.html, then run ./build.sh encode.
    rm -rf "$WEB/frames"; mkdir -p "$WEB/frames"
    for f in "$OUT"/frames/f_*.png; do
        magick "$f" -background "#${BG#0x}" -flatten -quality 82 -define webp:use-sharp-yuv=true \
            -define webp:method=6 "$WEB/frames/$(basename "${f%.png}").webp"
    done
    # where each part ends up in the last frame, for the viewer's callouts
    blend anchors --mode anchors --out "$WEB"
    echo "web: $(ls "$WEB"/frames | wc -l) frames, $(du -sh "$WEB" | cut -f1)"
fi

if [[ $what == all || $what == glb ]]; then
    blend glb --mode glb --out "$OUT"
    echo "glb: $(du -h "$OUT/streetsmart_device.glb" | cut -f1)"
fi

if [[ $what == all ]]; then
    blend blend --mode blend --out "$OUT"
fi

---
type: code-doc
component: Labelling rule
source: scripts/ignore_small_boxes.py, scripts/eval_false_alarms.py
tags:
  - code
  - dataset
  - labelling
---

# Labelling rule for pothole boxes

One rule for every image we label ourselves: the Arducam D-1 drives and the relabelling of the BharatPotHole phone recordings. Written on 2026-11-28, before any model was scored on relabelled data. Change it only before looking at new scores, and date the change.

## What gets a box

A **pothole** is a hole in a paved road surface where surface material is missing. It has a visible rim and depth: a dark or shadowed inside, broken edges, exposed base or aggregate, or water standing inside a hole whose edge you can see.

- Draw **one box per separate hole**, tight around the visible rim.
- If holes run together with no intact surface between them, draw **one box around the joined area**.
- A water-filled hole gets a box **only if its edge is visible**.
- If a hole is partly hidden (by a vehicle or the bonnet), box the visible part.

## What does not get a box

- Wet but intact surface, reflections, and puddles on intact surface with no visible hole edge
- Mud, dirt or gravel lying on the road
- Repair patches that are flush with the surface
- Cracks with no missing material, including alligator cracking that has not broken out
- Manhole covers, drains, raised lane markers, speed bumps, lane paint and shadows
- Unpaved roads and shoulders, where there is no paved layer to have a hole in

## Too small: leave it out

Do not box potholes smaller than **0.05% of the image area**. That is about 32×32 px in a 1920×1080 frame, or 46×23 px for a wide one. It is roughly a 50 cm pothole 8 m ahead of the Arducam; that distance is an estimate that assumes a 1.3 m mounting height and a 70° lens.

Such potholes are ignored in training and in scoring:

- `scripts/ignore_small_boxes.py` inpaints them out of training images.
- `scripts/eval_false_alarms.py --ignore-below 0.0005` ignores them in scoring.

## When unsure

Do not guess. Leave the hole unboxed **and** add the image name to `doubtful.txt`. Doubtful images are reviewed or left out. They are never used as pothole-free images.

## Pothole-free images

An image counts as pothole-free **only if a person checked the whole image**. An unlabelled frame is not a pothole-free frame.

The BharatPotHole empty-label frames broke this rule: real potholes sat in many of them (`runs/data_audit`, 2026-11-28). They are now kept out of training (`scripts/add_negatives_to_split.py --exclude-sources`).

## Video frames

Label every frame you keep, completely. If labelling every frame is too much, sample every Nth frame and label those completely. Never leave a frame half-labelled.

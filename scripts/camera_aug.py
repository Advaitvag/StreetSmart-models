"""Photometric "camera" augmentation for YOLO training.

The training sources were shot on different cameras (phone on a motorbike,
dashcams, a GoPro behind a windscreen, 4K cameras, handheld photos) that
differ in contrast, tone curve, sharpness, compression and resolution.
Ultralytics' default detection augmentation only varies hue, saturation and
brightness (hsv_h/s/v); its Albumentations step (blur, CLAHE, ...) is a no-op
here because albumentations is not installed, and is p=0.01 when it is.

CameraAug adds, per training sample (after mosaic/affine, before HSV):

    contrast x0.6-1.4 and gamma 0.6-1.6      p 0.5
    Gaussian blur (k 3/5)                    p 0.2
    motion blur (line kernel 5-15 px, any angle)  p 0.15
    resolution loss (down x0.35-0.75, back up)    p 0.25
    sensor noise (sigma 2-10)                p 0.2
    JPEG re-compression (quality 25-75)      p 0.3
    grayscale                                p 0.03

No geometry changes, so boxes stay as they are. install() swaps CameraAug in
for Ultralytics' Albumentations step; call it before building the trainer.
Validation and test images are never augmented.
"""

from __future__ import annotations

import random

import cv2
import numpy as np


class CameraAug:
    def __init__(self, p: float = 1.0, transforms=None) -> None:  # signature of ultralytics Albumentations
        self.p = p
        print("camera_aug: CameraAug in the training transforms (replaces Albumentations)", flush=True)

    def __call__(self, labels: dict) -> dict:
        if random.random() > self.p:
            return labels
        im = labels["img"]
        r = random.random
        if r() < 0.5:  # contrast around the mean, then a gamma curve
            c, m = random.uniform(0.6, 1.4), float(im.mean())
            g = float(np.exp(random.uniform(np.log(0.6), np.log(1.6))))
            x = np.arange(256, dtype=np.float32)
            lut = np.clip((np.clip((x - m) * c + m, 0, 255) / 255.0) ** g * 255.0, 0, 255).astype(np.uint8)
            im = cv2.LUT(im, lut)
        if r() < 0.2:
            k = random.choice((3, 5))
            im = cv2.GaussianBlur(im, (k, k), 0)
        if r() < 0.15:
            k = random.choice((5, 7, 9, 11, 13, 15))
            ker = np.zeros((k, k), np.float32)
            ker[k // 2, :] = 1.0
            rot = cv2.getRotationMatrix2D((k / 2 - 0.5, k / 2 - 0.5), random.uniform(0, 180), 1.0)
            ker = cv2.warpAffine(ker, rot, (k, k))
            im = cv2.filter2D(im, -1, ker / max(ker.sum(), 1e-6))
        if r() < 0.25:
            h, w = im.shape[:2]
            f = random.uniform(0.35, 0.75)
            small = cv2.resize(im, (max(1, int(w * f)), max(1, int(h * f))), interpolation=cv2.INTER_AREA)
            im = cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
        if r() < 0.2:
            n = np.random.normal(0, random.uniform(2, 10), im.shape).astype(np.float32)
            im = np.clip(im.astype(np.float32) + n, 0, 255).astype(np.uint8)
        if r() < 0.3:
            ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, random.randint(25, 75)])
            if ok:
                im = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if r() < 0.03:
            im = cv2.cvtColor(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        labels["img"] = np.ascontiguousarray(im)
        return labels


def install() -> None:
    """Make Ultralytics' v8_transforms use CameraAug in place of Albumentations."""
    import ultralytics.data.augment as aug

    aug.Albumentations = CameraAug

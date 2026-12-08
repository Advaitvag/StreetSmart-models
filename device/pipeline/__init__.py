"""StreetSmart on-device ML pipeline (Design 1 prototype, Orange Pi 5 Max / RK3588).

The same code runs on the PC (ONNX Runtime) and on the board (RKNN Lite, one NPU
core per model). Only numpy and OpenCV are needed on the board.

Modules:
    backends  - one network on ONNX Runtime or RKNN Lite
    detector  - YOLO box detectors: the pothole detector and the vehicle model (split-head export), optional plates
    roadseg   - road mask and road share per box
    motion    - frame-to-frame road-plane homography (predicts where a pothole moves)
    tracker   - one track per pothole (ByteTrack-style, ground-plane motion)
    cuts      - hard-cut / gap detection that ends all tracks
    privacy   - face and vehicle detection (a blurred vehicle hides its plate) and blurring
    records   - the record written once per pothole
"""

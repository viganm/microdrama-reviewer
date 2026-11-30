#!/bin/sh
# Fetch the CPU perception models (all permissively licensed) into backend/models.
set -e
cd "$(dirname "$0")"
fetch() { [ -s "$2" ] || curl -fsSL -o "$2" "$1"; }
fetch https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx face_detection_yunet_2023mar.onnx      # MIT
fetch https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx face_recognition_sface_2021dec.onnx # Apache-2.0
fetch https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/latest/face_landmarker.task face_landmarker.task          # Apache-2.0
fetch https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task hand_landmarker.task          # Apache-2.0
ls -la

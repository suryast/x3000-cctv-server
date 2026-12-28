"""Person detection with YOLOX-Nano (Apache-2.0) on OpenCV's DNN module."""
import os

import cv2
import numpy as np

SIZE = 416
MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models', 'yolox_nano.onnx')


class PersonDetector:
    def __init__(self, model=MODEL):
        self.net = cv2.dnn.readNetFromONNX(model)
        grids, strides = [], []
        for stride in (8, 16, 32):
            n = SIZE // stride
            x, y = np.meshgrid(np.arange(n), np.arange(n))
            grids.append(np.stack((x, y), 2).reshape(-1, 2))
            strides.append(np.full((n * n, 1), stride))
        self.grid = np.concatenate(grids)
        self.stride = np.concatenate(strides)

    def detect(self, image):
        """Return (score, (x, y, width, height)) of the likeliest person, or (0, None)."""
        scale = min(SIZE / image.shape[0], SIZE / image.shape[1])
        small = cv2.resize(image, (int(image.shape[1] * scale), int(image.shape[0] * scale)))
        canvas = np.full((SIZE, SIZE, 3), 114, np.uint8)
        canvas[:small.shape[0], :small.shape[1]] = small
        self.net.setInput(cv2.dnn.blobFromImage(canvas))
        out = self.net.forward()[0]
        scores = out[:, 4] * out[:, 5]          # objectness x class 0, "person"
        i = int(scores.argmax())
        if scores[i] <= 0:
            return 0.0, None
        centre = (out[i, :2] + self.grid[i]) * self.stride[i] / scale
        size = np.exp(out[i, 2:4]) * self.stride[i] / scale
        box = tuple(int(v) for v in (*(centre - size / 2), *size))
        return float(scores[i]), box

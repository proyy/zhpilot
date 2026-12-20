"""Exclude foreground objects from temporal texture accumulation; no output to driving models."""
import cv2
import numpy as np

from openpilot.selfdrive.ui.panorama.weights import model_path, verified


class Foreground:
  def __init__(self):
    path = model_path("yolox_s.onnx")
    if not verified(path):
      raise FileNotFoundError("Missing or incorrect YOLOX model")
    self.net = cv2.dnn.readNetFromONNX(str(path))
    self.canvas = np.full((640, 640, 3), 114, np.uint8)
    grids = []
    for stride in (8, 16, 32):
      n = 640 // stride
      y, x = np.indices((n, n))
      grids.append(np.stack((x, y, np.full_like(x, stride)), -1).reshape(-1, 3))
    self.grid = np.vstack(grids)

  def detect(self, rgb):
    self.canvas[:360] = rgb
    self.net.setInput(cv2.dnn.blobFromImage(self.canvas, swapRB=True))
    pred = self.net.forward()[0]
    conf = pred[:, 4] * np.max(pred[:, 5:13], axis=1)
    valid = conf > 0.35
    if not valid.any():
      return []
    p, g = pred[valid], self.grid[valid]
    size = np.exp(p[:, 2:4]) * g[:, 2:]
    xy = (p[:, :2] + g[:, :2])*g[:, 2:] - size/2
    boxes = np.hstack((xy, size)).round().astype(int)
    indices = cv2.dnn.NMSBoxes(boxes.tolist(), conf[valid].tolist(), 0.35, 0.5)
    return [(max(0, x-2), max(0, y-2), min(640, x+w+2), min(360, y+h+2))
            for x, y, w, h in boxes[np.asarray(indices, dtype=int).ravel()] if w >= 9 and h >= 8 and 0 < y + h <= 365 and x < 640 and x+w > 0]


def obscured(rgb):
  # Wiper blades, camera drop-outs. Reject a frame with a long dark occluder in the road region.
  gray = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), (160, 90))
  road = gray[26:78, 20:140]
  return float(np.mean(road < 24)) > 0.11 or float(road.std()) < 3

"""Geometry shared by the two perception layouts. Coordinates are metres, +y right, +z down."""
from dataclasses import dataclass
import math

import numpy as np


@dataclass(frozen=True)
class Lead:
  distance: float
  lateral: float


@dataclass
class Scene:
  path: np.ndarray
  lanes: list[tuple[np.ndarray, float]]
  edges: list[tuple[np.ndarray, float]]
  leads: list[Lead]


def _points(line, *, stationary=False) -> np.ndarray | None:
  # Do not connect across missing samples, project a folded path, or pass NaNs to the rasterizer.
  if not 2 <= len(line.x) == len(line.y) == len(line.z) <= 128:
    return None
  points = np.array([line.x, line.y, line.z], dtype=np.float64).T
  if not np.isfinite(points).all() or (np.abs(points[:, 1:]) > 200).any():
    return None
  if stationary:
    # At rest a good model often starts with several identical or slightly negative x values.
    # Show the car and any independent detections, without extrapolating a future path.
    return points[:0]
  stops = np.flatnonzero((np.diff(points[:, 0]) <= 0) | (points[1:, 0] > 120))
  if stops.size:
    points = points[:stops[0] + 1]
  return points if len(points) >= 2 and -1 <= points[0, 0] <= 3 and points[-1, 0] > 0 else None


def read_scene(model, radar, *, stationary=False) -> Scene | None:
  path = _points(model.position, stationary=stationary)
  if path is None:
    return None
  lanes = []
  for i, (line, prob) in enumerate(zip(model.laneLines, model.laneLineProbs, strict=False)):
    if i == 4:
      break
    if 0.35 <= prob <= 1 and (points := _points(line)) is not None:
      lanes.append((points, prob))
  edges = []
  for i, (edge, std) in enumerate(zip(model.roadEdges, model.roadEdgeStds, strict=False)):
    if i == 2:
      break
    if 0 <= std < 0.75 and (points := _points(edge)) is not None:
      edges.append((points, 1 - std))
  leads: list[Lead] = []
  if radar is not None:
    for lead in (radar.leadOne, radar.leadTwo):
      if lead.present and 0 < lead.dRel <= 120 and abs(lead.yRel) < 20:
        # radarState has the opposite lateral convention. Two hypotheses can describe one object.
        if not any(abs(l.distance - lead.dRel) < 3 and abs(l.lateral + lead.yRel) < 1.5 for l in leads):
          leads.append(Lead(lead.dRel, -lead.yRel))
  return Scene(path, lanes, edges, leads)


def clipped_path(scene: Scene) -> np.ndarray:
  path = scene.path
  if not scene.leads or not len(path):
    return path
  stop = scene.leads[0].distance - 1
  if stop >= path[-1, 0]:
    return path
  i = int(np.searchsorted(path[:, 0], stop))
  if i == 0:
    return path[:0]
  end = path[i - 1] + (path[i] - path[i - 1]) * ((stop - path[i - 1, 0]) / (path[i, 0] - path[i - 1, 0]))
  return np.vstack((path[:i], end))


class Projection:
  """Virtual chase camera looking over the car, converging to the front camera in the distance.

  A separate, fixed pinhole view is used in split mode. Neither camera samples or synthesizes
  pixels from the sides or rear. Only the model geometry is transformed.
  """
  def __init__(self, rect, camera_height: float, transform: np.ndarray | None):
    self.cx = rect.x + rect.width / 2
    self.top, self.height = rect.y, rect.height
    self.camera_height = camera_height
    self.transform = transform
    self.near_scale = min(rect.width / 6.8, rect.height * 0.137)
    self.focal = 0.94 * rect.height if transform is None else math.hypot(*transform[0, 1:])
    self.focal = max(self.focal, 500.0)

  def project(self, xyz: np.ndarray, *, path=False) -> np.ndarray:
    x, y, z = xyz.T
    elevation = z if path else z - self.camera_height
    if self.transform is None:
      scale = self.focal / (self.focal / self.near_scale + x)
      u = self.cx + y * scale
      v = self.top + self.height * 0.16 + scale * (self.height * 0.59 / self.near_scale + 0.25 * elevation)
    else:
      # Move the eye back and up near the ego car. Quadratic decay makes both the position
      # and its derivative match the front projection at the join distance.
      back = self.focal / self.near_scale
      near = np.maximum(0, 1 - x / (back * 2.5)) ** 2
      depth = x + back * near
      ground = self.camera_height + elevation
      px, py, pz = self.transform @ np.array([depth, y, ground])
      pz = np.maximum(pz, 0.25)
      u = px / pz
      v = py / pz
      # Anchor the synthetic foreground to the centre even with a yawed/tilted mount.
      origin = self.transform @ np.array([back, 0.0, self.camera_height])
      u += (self.cx - origin[0] / origin[2]) * near
      v += (self.top + 0.77 * self.height - origin[1] / origin[2]) * near
    return np.clip(np.column_stack((u, v)), -6000, 6000)

  def ribbon(self, xyz: np.ndarray, half_width: float, *, path=False) -> np.ndarray:
    offset = np.array([0, half_width, 0])
    return self.project(np.vstack((xyz - offset, xyz[::-1] + offset)), path=path)

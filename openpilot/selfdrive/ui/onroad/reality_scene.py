"""Geometry shared by the two perception layouts. Coordinates are metres, +y right, +z down."""
from dataclasses import dataclass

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


def centered_zoom(zoom, width, cx, vanishing_x):
  """Smallest uniform zoom that can center the forward axis without empty edges."""
  room = min(vanishing_x, 2*cx - vanishing_x)
  if room <= 0 or not np.isfinite(room):
    return zoom
  return max(zoom, min(zoom*1.12, (width/2 + 5) / room))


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
  """One fixed pinhole per view. A straight 3-D line must stay straight on screen.

  The camera calibration supplies the forward vanishing point, roll and pitch.
  The virtual eye is set back from the bumper. Changing that setback with each
  point's distance bends straight boundaries, especially on a yawed mount.
  """
  def __init__(self, rect, camera_height: float, transform: np.ndarray | None):
    self.cx = rect.x + rect.width / 2
    self.top, self.height = rect.y, rect.height
    self.camera_height = camera_height
    self.transform = transform
    self.near_scale = min(rect.width / 6.8, rect.height * 0.137)
    self.focal = 0.96 * rect.height
    self.back = self.focal / self.near_scale
    self.origin = np.array([self.cx, self.top + .96*self.height, 1.]) * self.back
    self.matrix = np.array([[self.cx, self.focal, 0.], [self.top + .22*self.height, 0., self.focal], [1., 0., 0.]])
    if transform is not None and np.isfinite(transform).all() and transform[2, 0] > .5:
      # Change focal length around the calibrated horizon, preserving rotation.
      vp = transform[:2, 0] / transform[2, 0]
      axes = transform[:2, :] - vp[:, None]*transform[2, :]
      focal = np.linalg.norm(axes[0])
      if focal > 1:
        self.matrix[2] = transform[2]
        self.matrix[:2] = vp[:, None]*transform[2] + axes*(self.focal/focal)
    self.horizon = self.matrix[1, 0] / self.matrix[2, 0]

  def project(self, xyz: np.ndarray, *, path=False) -> np.ndarray:
    # Model path z is relative to the car. Lane/edge z includes camera height.
    image = xyz @ self.matrix.T + self.origin
    if not path:
      image -= self.camera_height * self.matrix[:, 2]
    return np.clip(image[:, :2] / np.maximum(image[:, 2:], .25), -6000, 6000)

  def ribbon(self, xyz: np.ndarray, half_width: float, *, path=False) -> np.ndarray:
    offset = np.array([0, half_width, 0])
    return self.project(np.vstack((xyz - offset, xyz[::-1] + offset)), path=path)

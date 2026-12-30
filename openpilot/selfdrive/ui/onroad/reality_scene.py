"""Geometry shared by the two perception layouts. Coordinates are metres, +y right, +z down."""
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
  from openpilot.selfdrive.ui.onroad.reality_traffic import Vehicle


@dataclass(frozen=True)
class Lead:
  distance: float
  lateral: float
  vision: tuple[float, float] | None = None
  vision_only: bool = False


@dataclass
class Scene:
  path: np.ndarray
  lanes: list[tuple[np.ndarray, float]]
  edges: list[tuple[np.ndarray, float]]
  leads: list[Lead]
  traffic: list["Vehicle"] = field(default_factory=list)
  markers: list[Lead] | None = None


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


def read_scene(model, radar, *, stationary=False, model_time=0) -> Scene | None:
  path = _points(model.position, stationary=stationary)
  if path is None:
    return None
  lanes = []
  for i, (line, prob) in enumerate(zip(model.laneLines, model.laneLineProbs, strict=False)):
    if i == 4:
      break
    if 0.24 < prob <= 1 and (points := _points(line)) is not None:
      lanes.append((points, prob*min(1., (prob-.24)/.20)))
  edges = []
  for i, (edge, std) in enumerate(zip(model.roadEdges, model.roadEdgeStds, strict=False)):
    if i == 2:
      break
    if 0 <= std < 1. and (points := _points(edge)) is not None:
      edges.append((points, (1-std)*min(1., (1-std)/.23)))
  leads: list[Lead] = []
  if radar is not None:
    # radard uses leadsV3[0:2] in that order. Only associate a model
    # bearing with a radar hypothesis from the same or adjacent packet.
    model_leads = getattr(model, "leadsV3", ())
    source_time = getattr(radar, "mdMonoTime", 0)
    synced = model_time > 0 and source_time > 0 and abs(source_time-model_time) <= 75_000_000
    for i, lead in enumerate((radar.leadOne, radar.leadTwo)):
      if lead.present and 0 < lead.dRel <= 120 and abs(lead.yRel) < 20:
        # radarState has the opposite lateral convention. Two hypotheses can describe one object.
        if not any(abs(l.distance - lead.dRel) < 3 and abs(l.lateral + lead.yRel) < 1.5 for l in leads):
          hint = None
          if synced and i < len(model_leads) and lead.radar and lead.modelProb > .5:
            v = model_leads[i]
            if v.prob > .5 and v.x and v.y and 3 < v.x[0] < 150 and abs(v.y[0]) < 20:
              if abs(v.x[0]-lead.dRel) < max(5., v.x[0]*.29):
                hint = (v.x[0], v.y[0])
          leads.append(Lead(lead.dRel, -lead.yRel, hint, synced and not lead.radar))
  return Scene(path, lanes, edges, leads)


class RoadFilter:
  """Stabilise display geometry at equal forward ranges, never by sample index."""
  def __init__(self):
    self.previous = None
    self.stamp = None

  def update(self, scene, stamp):
    last = self.previous
    dt = stamp-self.stamp if self.stamp is not None else 0.
    self.stamp = stamp
    if last is not None and dt == 0 and bool(len(scene.path)) == bool(len(last.path)):
      # Redrawing one model packet must not integrate the same measurement
      # twice. Radar can still deliver a new lead at this timestamp.
      return replace(scene, path=last.path, lanes=last.lanes, edges=last.edges)
    if last is not None and 0 < dt < .30:
      def blend(points, prior, tau):
        if not len(points) or not len(prior):
          return points
        d = points[:, 0]
        old = np.column_stack([np.interp(d, prior[:, 0], a) for a in prior[:, 1:].T])
        delta = old-points[:, 1:]
        # Follow actual changes of curvature quickly and damp small oscillations.
        limit = .24 + d*.011
        gain = np.exp(-dt/tau) / (1 + (np.abs(delta[:, 0])/limit)**2)
        gain[(d < prior[0, 0]) | (d > prior[-1, 0])] = 0.
        out = points.copy()
        out[:, 1:] += gain[:, None]*delta
        return out

      def lines(current, previous, tau):
        out = []
        for pts, confidence in current:
          # Missing lines disappear immediately. A newly visible neighbour
          # must not inherit another lane's position or opacity.
          match = min(previous, key=lambda pair: abs(pair[0][0, 1]-pts[0, 1]), default=None)
          if match is not None and abs(match[0][0, 1]-pts[0, 1]) < .95:
            pts = blend(pts, match[0], tau)
            confidence += (match[1]-confidence)*np.exp(-dt/tau)
          out.append((pts, confidence))
        return out

      scene = replace(scene, path=blend(scene.path, last.path, .125),
                      lanes=lines(scene.lanes, last.lanes, .16), edges=lines(scene.edges, last.edges, .22))
    self.previous = scene
    return scene


def clipped_path(scene: Scene) -> np.ndarray:
  path = scene.path
  if not scene.leads or not len(path):
    return path
  # Keep the primary lead as a limit. A closer second hypothesis only
  # shortens the ribbon when it overlaps the predicted corridor.
  stop = scene.leads[0].distance - 1
  for lead in scene.leads[1:]:
    if abs(lead.lateral - np.interp(lead.distance, path[:, 0], path[:, 1])) < 1.65:
      stop = min(stop, lead.distance - 1)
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
    self.near_scale = min(rect.width / 9., rect.height * .085)
    self.focal = 1.25 * rect.height
    self.back = self.focal / self.near_scale
    # In the independent SR camera, zero range is the front bumper.
    # Leave space below it for the ego mesh, even in a standstill queue.
    ground = .96 if transform is not None else .674
    self.origin = np.array([self.cx, self.top + ground*self.height, 1.]) * self.back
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

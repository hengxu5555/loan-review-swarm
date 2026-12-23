"""Coordinate conversion to page points with a top-left origin."""

from loanreview.schemas.common import BBox


def from_bottom_left(x0: float, y0: float, x1: float, y1: float, page_height: float) -> BBox:
    return BBox(x0=x0, y0=page_height - y1, x1=x1, y1=page_height - y0)


def rotate_bbox(box: BBox, width: float, height: float, degrees: int) -> BBox:
    """Clockwise rotation in the top-left coordinate system."""
    rotation = degrees % 360
    if rotation == 0:
        return box
    if rotation == 90:
        return BBox(x0=height - box.y1, y0=box.x0, x1=height - box.y0, y1=box.x1)
    if rotation == 180:
        return BBox(x0=width - box.x1, y0=height - box.y1, x1=width - box.x0, y1=height - box.y0)
    if rotation == 270:
        return BBox(x0=box.y0, y0=width - box.x1, x1=box.y1, y1=width - box.x0)
    raise ValueError("PDF page rotation must be a multiple of 90 degrees")

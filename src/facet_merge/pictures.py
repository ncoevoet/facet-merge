"""Reading and writing pictures. Names with accents work on Windows too, where OpenCV cannot open them itself."""

from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageCms, ImageOps

from facet_merge.texts import Text

cv2.setNumThreads(max(1, cv2.getNumberOfCPUs() // 2))
cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)  # it warns about every photo tag in a TIFF
Image.MAX_IMAGE_PIXELS = 400_000_000
_SRGB_PROFILE = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
SRGB = _SRGB_PROFILE.tobytes()
JPEG_QUALITY = 93
NOT_PACKED, LZW = 1, 5  # how a TIFF is stored: packing 16 bits takes longer than writing them
_MODES = {"GRAY": "L", "CMYK": "CMYK"}  # the colours a profile speaks about, as Pillow names them; else RGB
_SAME = 3  # of 255: two profiles this close are the same colours


class PictureError(Exception):
    """A picture that cannot be read or written."""


def read(path: Path) -> np.ndarray:
    """A picture as it is stored: 8 or 16 bits, BGR or BGRA."""
    try:
        picture = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
    except cv2.error:  # an empty file
        picture = None
    if picture is None:
        raise PictureError(Text("file.not_read", file=path.name))
    return picture


def write(path: Path, picture: np.ndarray, compression: int = NOT_PACKED) -> None:
    done, data = cv2.imencode(path.suffix, picture, [cv2.IMWRITE_TIFF_COMPRESSION, compression])
    if not done:
        raise PictureError(Text("file.not_written", file=path.name))
    data.tofile(path)


def _in_srgb(picture: Image.Image, profile: bytes) -> Image.Image:
    theirs = ImageCms.ImageCmsProfile(BytesIO(profile))
    mode = _MODES.get(theirs.profile.xcolor_space.strip(), "RGB")
    return ImageCms.ImageCmsTransform(theirs, _SRGB_PROFILE, mode, "RGB").apply(picture.convert(mode))


def read_camera_picture(path: Path) -> np.ndarray:
    """A picture with 8 bits, in sRGB and upright, as 16 bits, so that it can be merged with developed RAW files."""
    try:
        with Image.open(path) as image:
            profile = image.info.get("icc_profile")
            upright = ImageOps.exif_transpose(image)
            picture = _in_srgb(upright, profile) if profile else upright.convert("RGB")
    except (OSError, ValueError, ImageCms.PyCMSError, Image.DecompressionBombError) as error:
        raise PictureError(Text("file.not_read_because", file=path.name, reason=error)) from error
    return cv2.cvtColor(np.asarray(picture), cv2.COLOR_RGB2BGR).astype(np.uint16) * 257


def _is_srgb(profile: bytes) -> bool:
    """Whether a profile means the same colours as sRGB, whatever its name."""
    steps = np.linspace(0, 255, 9).astype(np.uint8)
    colours = np.stack(np.meshgrid(steps, steps, steps), axis=-1).reshape(27, 27, 3)
    try:
        same = np.asarray(_in_srgb(Image.fromarray(colours), profile))
    except (OSError, ValueError, ImageCms.PyCMSError):
        return False
    return int(np.abs(same.astype(int) - colours).max()) <= _SAME


def read_tiff(path: Path) -> np.ndarray:
    """A TIFF in sRGB with 16 bits. Pillow, which knows about profiles, reads 8 bits only."""
    picture = read(path)
    if picture.dtype == np.uint8:
        return read_camera_picture(path)
    if picture.dtype != np.uint16:
        raise PictureError(Text("file.wrong_depth", file=path.name))
    try:
        with Image.open(path) as image:
            profile = image.info.get("icc_profile")
    except OSError as error:
        raise PictureError(Text("file.not_read_because", file=path.name, reason=error)) from error
    if profile and not _is_srgb(profile):
        raise PictureError(Text("file.not_srgb", file=path.name))
    return cv2.cvtColor(picture, cv2.COLOR_GRAY2BGR) if picture.ndim == 2 else without_alpha(picture)


def without_alpha(picture: np.ndarray) -> np.ndarray:
    return picture[:, :, :3] if picture.ndim == 3 and picture.shape[2] == 4 else picture


def save_jpeg(path: Path, picture: np.ndarray, longest: int | None = None) -> None:
    if picture.dtype == np.uint16:
        picture = cv2.convertScaleAbs(picture, alpha=1 / 257)
    image = Image.fromarray(cv2.cvtColor(without_alpha(picture), cv2.COLOR_BGR2RGB))
    if longest:
        image.thumbnail((longest, longest), Image.Resampling.LANCZOS)
    image.save(path, "JPEG", quality=JPEG_QUALITY, subsampling=0 if longest is None else 2, icc_profile=SRGB)

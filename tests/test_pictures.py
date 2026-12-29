import cv2
import numpy as np
import pytest
from PIL import Image, ImageCms

from facet_merge import pictures
from facet_merge.pictures import PictureError

FOREIGN = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB")).tobytes()


def test_a_camera_picture_is_turned_upright(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6  # turned a quarter
    Image.new("RGB", (60, 40), "red").save(tmp_path / "a.jpg", exif=exif)
    picture = pictures.read_camera_picture(tmp_path / "a.jpg")
    assert picture.shape == (60, 40, 3)
    assert picture.dtype == np.uint16
    assert picture[30, 20, 2] > 60_000 > 5_000 > picture[30, 20, 0]


def test_a_name_with_accents_can_be_written_and_read(tmp_path):
    picture = np.full((20, 30, 3), 40_000, np.uint16)
    pictures.write(tmp_path / "é ü.tif", picture)
    assert np.array_equal(pictures.read(tmp_path / "é ü.tif"), picture)
    pictures.save_jpeg(tmp_path / "é ü.jpg", picture, longest=10)
    assert cv2.imdecode(np.fromfile(tmp_path / "é ü.jpg", np.uint8), 1).shape[1] == 10


def test_a_packed_tiff_is_smaller_and_the_same(tmp_path):
    picture = np.full((200, 300, 3), 40_000, np.uint16)
    pictures.write(tmp_path / "a.tif", picture)
    pictures.write(tmp_path / "b.tif", picture, pictures.LZW)
    assert (tmp_path / "b.tif").stat().st_size < (tmp_path / "a.tif").stat().st_size / 10
    assert np.array_equal(pictures.read(tmp_path / "b.tif"), picture)


@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA"])
def test_a_tiff_with_8_bits_is_read_in_colour_with_16(tmp_path, mode):
    Image.new(mode, (30, 20), 100 if mode == "L" else (100, 100, 100)).save(tmp_path / "a.tif")
    picture = pictures.read_tiff(tmp_path / "a.tif")
    assert (picture.shape, picture.dtype) == ((20, 30, 3), np.uint16)
    assert np.all(picture == 100 * 257)


@pytest.mark.parametrize("shape", [(20, 30), (20, 30, 3), (20, 30, 4)])
def test_a_tiff_with_16_bits_keeps_every_value(tmp_path, shape):
    pictures.write(tmp_path / "a.tif", np.full(shape, 12_345, np.uint16))
    picture = pictures.read_tiff(tmp_path / "a.tif")
    assert (picture.shape, picture.dtype) == ((20, 30, 3), np.uint16)
    assert np.all(picture == 12_345)


def test_a_tiff_with_16_bits_must_be_in_srgb(tmp_path):
    grey = Image.fromarray(np.full((20, 30), 12_345, np.uint16))
    grey.save(tmp_path / "ours.tif", icc_profile=pictures.SRGB)
    assert np.all(pictures.read_tiff(tmp_path / "ours.tif") == 12_345)
    grey.save(tmp_path / "other.tif", icc_profile=FOREIGN)
    with pytest.raises(PictureError, match=r"other\.tif is a TIFF .* not in sRGB"):
        pictures.read_tiff(tmp_path / "other.tif")


def test_a_tiff_of_another_depth_is_refused(tmp_path):
    cv2.imwrite(str(tmp_path / "a.tif"), np.zeros((20, 30, 3), np.float32))
    with pytest.raises(PictureError, match="neither 8 nor 16 bits"):
        pictures.read_tiff(tmp_path / "a.tif")


@pytest.mark.parametrize("content", [b"", b"no picture"])
def test_a_damaged_picture_is_named(tmp_path, content):
    (tmp_path / "a.tif").write_bytes(content)
    for read in (pictures.read, pictures.read_tiff, pictures.read_camera_picture):
        with pytest.raises(PictureError, match=r"a\.tif cannot be read"):
            read(tmp_path / "a.tif")

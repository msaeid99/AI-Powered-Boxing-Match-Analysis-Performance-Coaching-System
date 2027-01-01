"""The profile picture."""

import io

import pytest
from conftest import register_and_login
from PIL import Image

import config
import storage
from services import pictures

URL, ME = "/api/v1/users/me/picture", "/api/v1/users/me"


@pytest.fixture
def files(monkeypatch):
    saved: dict[str, bytes] = {}
    monkeypatch.setattr(
        storage, "write", lambda key, data, kind: saved.update({key: data})
    )
    monkeypatch.setattr(storage, "read", saved.get)
    monkeypatch.setattr(storage, "delete", lambda key: saved.pop(key, None))
    return saved


@pytest.fixture
def me(client):
    return register_and_login(client, "karim@example.com")


def picture(size=(900, 600), kind="JPEG", colour="red", mode="RGB", **extra):
    out = io.BytesIO()
    Image.new(mode, size, colour).save(out, kind, **extra)
    return out.getvalue()


def put(client, headers, data):
    return client.put(URL, content=data, headers=headers)


def opened(client, headers):
    answer = client.get(URL, headers=headers)
    assert answer.headers["content-type"] == "image/jpeg"
    return Image.open(io.BytesIO(answer.content))


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
def test_a_picture_becomes_a_square(client, me, files, kind):
    assert client.get(ME, headers=me).json()["picture_at"] is None
    assert put(client, me, picture(kind=kind)).json()["picture_at"]
    image = opened(client, me)
    assert (image.format, image.size) == ("JPEG", (512, 512))
    assert client.get(ME, headers=me).json()["picture_at"]


def test_the_place_is_removed_and_the_picture_turned(client, me, files):
    source = Image.new("RGB", (800, 800), "blue")
    source.paste("red", (0, 0, 400, 800))  # the left half
    exif = Image.Exif()
    exif[0x0112] = 6  # the phone was held upright: turn it to the right
    exif.get_ifd(0x8825)[1] = "N"  # GPS
    out = io.BytesIO()
    source.save(out, "JPEG", exif=exif)
    assert b"Exif" in out.getvalue()
    put(client, me, out.getvalue())
    [saved] = files.values()
    assert b"Exif" not in saved
    image = opened(client, me)
    top, bottom = image.getpixel((256, 20)), image.getpixel((256, 490))
    assert top[0] > 200 and bottom[2] > 200


def test_see_through_parts_become_white(client, me, files):
    data = picture(kind="PNG", mode="RGBA", colour=(0, 0, 0, 0))
    put(client, me, data)
    assert min(opened(client, me).getpixel((9, 9))) > 250


@pytest.mark.parametrize(
    "data",
    [b"", b"hello", b"<svg xmlns='http://www.w3.org/2000/svg'/>", picture()[:300]],
)
def test_not_a_picture(client, me, files, data):
    answer = put(client, me, data)
    assert (answer.status_code, answer.json()["code"]) == (415, "not_a_picture")
    assert files == {}


def test_other_kinds(client, me, files):
    assert put(client, me, picture(kind="GIF")).status_code == 415


def test_too_large(client, me, files, monkeypatch):
    monkeypatch.setattr(config, "MAX_PICTURE_SIZE", 1000)
    answer = put(client, me, b"x" * 1001)
    assert (answer.status_code, answer.json()["code"]) == (413, "picture_too_large")


def test_a_small_file_with_a_huge_picture(client, me, files, monkeypatch):
    monkeypatch.setattr(pictures, "MAX_PIXELS", 100)
    assert put(client, me, picture()).status_code == 413


def test_remove(client, me, files):
    put(client, me, picture())
    assert client.delete(URL, headers=me).json()["picture_at"] is None
    assert files == {}
    assert client.get(URL, headers=me).json()["code"] == "picture_not_found"
    assert client.delete(URL, headers=me).status_code == 200


def test_pictures_are_private(client, me, files):
    put(client, me, picture())
    stranger = register_and_login(client, "other@example.com")
    assert client.get(URL, headers=stranger).status_code == 404
    assert client.get(URL).status_code == 401
    assert client.put(URL, content=picture()).status_code == 401


def test_not_too_often(client, me, files, monkeypatch):
    monkeypatch.setattr(config, "PICTURES_PER_MINUTE", 1)
    codes = [put(client, me, picture()).status_code for _ in range(2)]
    assert codes == [200, 429]

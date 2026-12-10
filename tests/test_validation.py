from io import BytesIO

import pytest
from PIL import Image
from werkzeug.datastructures import FileStorage
from werkzeug.security import generate_password_hash

import app


@pytest.mark.parametrize('address', [
    'user@example.com',
    'first.last+tag@sub.domain.ru',
    'A_1@mail.io',
])
def test_validate_email_accepts_valid_addresses(address):
    assert app.validate_email(address) is True


@pytest.mark.parametrize('address', [
    '',
    None,
    'plainaddress',
    'user@',
    '@example.com',
    'user@example',
    'user example@mail.com',
])
def test_validate_email_rejects_invalid_addresses(address):
    assert app.validate_email(address) is False


@pytest.mark.parametrize('filename,expected', [
    ('photo.jpg', True),
    ('PHOTO.JPEG', True),
    ('image.png', True),
    ('animation.gif', True),
    ('picture.webp', True),
    ('document.pdf', False),
    ('script.js', False),
    ('no-extension', False),
    ('', False),
])
def test_allowed_file(filename, expected):
    assert app.allowed_file(filename) is expected


def test_password_hash_roundtrip():
    password_hash = app.hash_password('StrongPass123')
    assert password_hash != 'StrongPass123'
    assert app.verify_password(password_hash, 'StrongPass123') == (True, False)
    assert app.verify_password(password_hash, 'wrong') == (False, False)


def test_legacy_plaintext_password_is_detected():
    assert app.verify_password('old-plain-password', 'old-plain-password') == (True, True)
    assert app.verify_password('old-plain-password', 'another') == (False, True)


def test_demo_hash_is_valid():
    demo_hash = generate_password_hash('Demo12345')
    assert app.verify_password(demo_hash, 'Demo12345')[0] is True


def _image_bytes(image_format='PNG'):
    buffer = BytesIO()
    Image.new('RGB', (8, 8), color='#4a90e2').save(buffer, format=image_format)
    buffer.seek(0)
    return buffer


def test_save_avatar_accepts_real_image_and_fixes_extension(tmp_path, monkeypatch):
    monkeypatch.setattr(app, 'UPLOAD_FOLDER', str(tmp_path))
    upload = FileStorage(stream=_image_bytes('PNG'), filename='avatar.jpg')

    db_path = app.save_avatar(upload, 'test')

    assert db_path.startswith('uploads/')
    assert db_path.endswith('.png')
    assert (tmp_path / db_path.split('/', 1)[1]).is_file()


def test_save_avatar_rejects_fake_image(tmp_path, monkeypatch):
    monkeypatch.setattr(app, 'UPLOAD_FOLDER', str(tmp_path))
    upload = FileStorage(stream=BytesIO(b'not an image'), filename='avatar.png')

    assert app.save_avatar(upload, 'test') is None

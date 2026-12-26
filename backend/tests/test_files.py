"""File types and model answers that need care before they are used."""

import io

import pytest
from PIL import Image

from app.config import Settings
from app.extraction.ocr import load_pages
from app.llm import second_look
from app.llm.gemini import Image as ModelImage
from app.llm.gemini import ModelUnavailableError
from app.services.fetch import check_public_url
from app.services.jobs import PermanentError


def saved(image, kind, **options):
    buffer = io.BytesIO()
    image.save(buffer, format=kind, **options)
    return buffer.getvalue()


def test_iphone_photo_is_opened():
    assert load_pages(saved(Image.new("RGB", (64, 64), "white"), "HEIF"))[0].size == (64, 64)


def test_extra_pictures_inside_a_phone_photo_are_ignored():
    photo = Image.new("RGB", (64, 64), "white")
    content = saved(photo, "MPO", save_all=True, append_images=[photo])
    assert len(load_pages(content)) == 1


def test_every_page_of_a_tiff_is_read():
    page = Image.new("RGB", (20, 20), "white")
    assert len(load_pages(saved(page, "TIFF", save_all=True, append_images=[page, page]))) == 3


def test_transparent_picture_gets_a_white_background():
    clear = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
    assert load_pages(saved(clear, "PNG"))[0].getpixel((5, 5)) == (255, 255, 255)


def test_model_numbers_are_cleaned(monkeypatch):
    answer = {"doc_type": "bill", "items": [], "age": "45 years", "room_days": "3.0"}
    monkeypatch.setattr(second_look, "ask", lambda *a, **k: answer)
    page = second_look.read_with_model(ModelImage(b""), None)
    assert (page.get("age"), page.get("room_days")) == ("45", "3")


@pytest.mark.parametrize("answer", [{}, {"doc_type": "menu", "items": []}, None])
def test_broken_model_answer_falls_back_to_ocr(monkeypatch, answer):
    monkeypatch.setattr(second_look, "ask", lambda *a, **k: answer)
    with pytest.raises(ModelUnavailableError):
        second_look.read_with_model(ModelImage(b""), None)


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "[::1]", "[64:ff9b::a9fe:a9fe]"]
)
def test_private_addresses_are_refused(host):
    with pytest.raises(PermanentError, match="private"):
        check_public_url(f"http://{host}/file.pdf")


@pytest.mark.parametrize("ending", ["", "/", "/rest/v1", "/rest/v1/"])
def test_storage_address_accepts_the_data_api_form(ending):
    settings = Settings(
        database_url="postgresql://localhost/none",
        app_secret="x" * 32,
        supabase_url=f"https://project.supabase.co{ending}",
    )
    assert settings.supabase_url == "https://project.supabase.co"

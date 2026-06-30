import app


def test_extract_images_url_and_data():
    msgs = [
        {"role": "user", "content": "read this"},
        {"role": "user", "content": [
            {"type": "text", "text": "what is here"},
            {"type": "image_url", "image_url": {"url": "https://x/a.png"}},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}},
        ]},
    ]
    assert list(app.extract_images(msgs)) == [
        ("url", "https://x/a.png"),
        ("data", "QUJD"),
    ]


def test_extract_images_ignores_text_only_and_empty():
    assert list(app.extract_images([{"role": "user", "content": "plain"}])) == []
    assert list(app.extract_images([{"role": "user", "content": []}])) == []
    assert list(app.extract_images([{"role": "user", "content": [
        {"type": "image_url", "image_url": {}},
    ]}])) == []


def test_parse_ocr_response_joins_multiple():
    payload = {"ParsedResults": [{"ParsedText": "Hello\r\n"}, {"ParsedText": "World"}]}
    assert app.parse_ocr_response(payload) == "Hello\nWorld"


def test_parse_ocr_response_preserves_internal_lines():
    payload = {"ParsedResults": [{"ParsedText": "Line1\r\nLine2\r\n"}]}
    assert app.parse_ocr_response(payload) == "Line1\nLine2"


def test_parse_ocr_response_empty():
    assert app.parse_ocr_response({}) == ""
    assert app.parse_ocr_response({"ParsedResults": []}) == ""

import pytest

from hdocsyngen.procurement import DPI, NUMBER, display_matrix, numeric_value, raster_box, visual


@pytest.mark.parametrize(("rotation", "expected"), [
    (0, (10, 60, 30, 90)),
    (90, (10, 10, 40, 30)),
    (180, (50, 10, 70, 40)),
    (270, (60, 50, 90, 70)),
])
def test_shifted_crop_projects_into_each_rotated_display(rotation, expected):
    crop = [12, 18, 92, 118]
    box = [22, 28, 42, 58]
    assert raster_box(box, display_matrix(crop, rotation)) == pytest.approx(
        [edge * DPI / 72 for edge in expected]
    )


def test_bidi_number_groups_keep_signs_and_currency():
    pytest.importorskip("bidi")
    text = "סעיף 4.2.1 כולל −12,799.50 ₪ בתאריך 05/11/2031"
    drawn, positions = visual(text)
    literals = []
    for number in NUMBER.finditer(text):
        lo, hi = number.span()
        assert "".join(ch for ch, offset in zip(drawn, positions) if lo <= offset < hi) == number.group()
        literals.append(numeric_value(number.group(), "item_no"))
    assert literals == [("clause", "4.2.1"), ("amount", "-12799.50"), ("date", "2031-11-05")]

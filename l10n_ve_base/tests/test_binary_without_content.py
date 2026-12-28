import base64

from odoo.tests import tagged
from odoo.tests.common import TransactionCase

CONTENT = base64.b64encode(b"file content").decode()


@tagged("post_install", "-at_install")
class TestBinaryWithoutContent(TransactionCase):
    """A binary value with a name and no content must not break the forms."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company

    def _to_cache(self, value):
        return self.company._fields["logo"].convert_to_cache(value, self.company)

    def test_named_value_without_content_is_empty(self):
        for content in ("", False, None):
            with self.subTest(content=content):
                value = {"filename": "favicon.ico", "content": content, "size": 1150}
                self.assertIsNone(self._to_cache(value))

    def test_named_value_with_content_keeps_name_and_content(self):
        value = self._to_cache({"filename": "logo.txt", "content": CONTENT})
        self.assertEqual(value.filename, "logo.txt")
        self.assertEqual(value.content, b"file content")

    def test_missing_content_key_is_still_rejected(self):
        with self.assertRaises(ValueError):
            self._to_cache({"size": 10})

    def test_onchange_with_named_value_without_content(self):
        result = self.env["res.company"].onchange(
            {
                "name": "Company",
                "logo": {"filename": "logo.png", "content": "", "size": 1150},
            },
            ["name"],
            {"name": {}, "logo": {}},
        )
        self.assertIn("value", result)

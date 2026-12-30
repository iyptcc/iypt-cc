from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse


class HelpTests(TestCase):
    def test_help_pages(self):
        index = self.client.get(reverse("about:help"))
        self.assertContains(index, 'href="faq.md"')
        self.assertContains(self.client.get("/about/faq.md"), "<h2>FAQ</h2>")
        for page in Path(__file__).with_name("pages").glob("*.md"):
            with self.subTest(page=page.name):
                self.assertEqual(
                    self.client.get(f"/about/{page.name}").status_code, 200
                )

    def test_only_bundled_markdown(self):
        for page in ("missing.md", "faq.txt", "nested/faq.md", "/faq.md", "../faq.md"):
            with self.subTest(page=page):
                self.assertEqual(self.client.get("/about/" + page).status_code, 404)

    def test_link_outside_pages_is_rejected(self):
        with TemporaryDirectory() as folder:
            pages = Path(folder).resolve() / "pages"
            pages.mkdir()
            other = pages.parent / "other.md"
            other.write_text("private")
            (pages / "link.md").symlink_to(other)
            with patch("apps.about.views.PAGES", pages):
                self.assertEqual(self.client.get("/about/link.md").status_code, 404)

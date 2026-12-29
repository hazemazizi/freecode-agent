import unittest

from slugify import slugify


class SlugifyTest(unittest.TestCase):
    def test_lowercase(self):
        self.assertEqual(slugify("Hello"), "hello")

    def test_spaces_and_punctuation(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")

    def test_repeated_separators(self):
        self.assertEqual(slugify("a  --  b"), "a-b")

    def test_leading_trailing(self):
        self.assertEqual(slugify("  hi there  "), "hi-there")


if __name__ == "__main__":
    unittest.main()

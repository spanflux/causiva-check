"""Finding a quote word for word in a source's text."""
import unittest

from causiva_check.textmatch import find


class LineEndings(unittest.TestCase):
    def test_a_table_row_after_a_label_that_ends_in_a_hyphen(self):
        page = ("Area                 Single-family   Multi-family   Total   Share\n"
                "Northport-Carver-\n"
                "                     41,302          12,518         53,820  23.3%\n"
                "Greenfield\n")
        self.assertIsNotNone(find("41,302          12,518         53,820  23.3%", page, 0.9))

    def test_a_range_of_years_split_over_two_lines(self):
        self.assertIsNotNone(find("in 2020-2025", "Permits rose in 2020-\n2025 in every county.", 1.0))

    def test_a_word_split_over_two_lines_is_still_joined(self):
        self.assertIsNotNone(find("more apartments were built", "In 2024 more apart-\n  ments were built.", 1.0))


if __name__ == "__main__":
    unittest.main()

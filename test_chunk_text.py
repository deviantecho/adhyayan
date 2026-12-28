"""Offline tests for the section chunker's word-window splitter.

scripts.chunk_text only reads and writes files when run as a script, so
importing split_into_subchunks here has no side effects and needs no
third-party dependencies.
"""
import unittest

from scripts.chunk_text import section_pattern, split_into_subchunks


def words(count):
    return " ".join(f"w{i}" for i in range(count))


class SplitIntoSubchunksTests(unittest.TestCase):
    def test_short_text_is_one_chunk(self):
        self.assertEqual(split_into_subchunks("one two three"), ["one two three"])

    def test_empty_text_has_no_chunks(self):
        self.assertEqual(split_into_subchunks(""), [])
        self.assertEqual(split_into_subchunks("   \n  "), [])

    def test_windows_advance_by_max_words_minus_overlap(self):
        chunks = split_into_subchunks(words(10), max_words=4, overlap=1)
        self.assertEqual(
            chunks,
            ["w0 w1 w2 w3", "w3 w4 w5 w6", "w6 w7 w8 w9", "w9"],
        )

    def test_zero_overlap_tiles_without_repeating_words(self):
        chunks = split_into_subchunks(words(6), max_words=3, overlap=0)
        self.assertEqual(chunks, ["w0 w1 w2", "w3 w4 w5"])

    def test_every_word_appears_in_some_chunk(self):
        chunks = split_into_subchunks(words(600))
        covered = set(" ".join(chunks).split())
        self.assertEqual(covered, {f"w{i}" for i in range(600)})
        self.assertTrue(all(len(chunk.split()) <= 250 for chunk in chunks))

    def test_invalid_window_sizes_are_rejected(self):
        for kwargs in (
            {"max_words": 0},
            {"max_words": -5},
            {"max_words": 10, "overlap": 10},
            {"max_words": 10, "overlap": 11},
            {"max_words": 10, "overlap": -1},
        ):
            with self.assertRaises(ValueError):
                split_into_subchunks(words(20), **kwargs)


class SectionPatternTests(unittest.TestCase):
    def test_numbered_section_headings_match(self):
        self.assertTrue(section_pattern.match("1.1 Introduction"))
        self.assertTrue(section_pattern.match("10.2.3 Chemical Reactions"))

    def test_body_lines_do_not_match(self):
        self.assertFalse(section_pattern.match("1. Mix the solutions"))
        self.assertFalse(section_pattern.match("In 2026 the chapter"))
        self.assertFalse(section_pattern.match("1.1 introduction"))


if __name__ == "__main__":
    unittest.main()

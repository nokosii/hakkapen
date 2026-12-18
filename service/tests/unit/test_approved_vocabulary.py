"""User corrections are exact, do not rewrite sentences, and never invent pinyin."""
import unittest

from hakka_service.approved_vocabulary import approved_headword


class ApprovedVocabularyTests(unittest.TestCase):
    def test_corrected_bird_name_and_source(self):
        answer = approved_headword(" 啄木鳥 ")
        self.assertIn("客語：啄樹鳥", answer)
        self.assertIn("使用者校訂詞彙", answer)
        self.assertIn("未提供各腔調讀音", answer)

    def test_unknown_words_and_sentences_are_not_rewritten(self):
        for text in ("鳥", "啄", "啄木鳥在樹上", "啄木鳥怎麼說", "啄樹鳥", ""):
            self.assertIsNone(approved_headword(text))

    def test_pinyin_is_not_invented(self):
        self.assertIn("尚無這筆校訂詞的核定拼音", approved_headword("啄木鳥", True))
        self.assertNotIn("拼音", approved_headword("啄木鳥"))

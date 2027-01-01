"""Offline tests for the production query-rewrite prompt.

scripts.query_rewriting is a pure string builder shared by the RAG engine
and evaluation, with no third-party dependencies, so its prompt contract
can be pinned in CI. The dependency-heavy experiment suite covers the
last-six-messages window; these tests cover the rest of the format.
"""
import unittest

from scripts.query_rewriting import rewrite_prompt


class RewritePromptTests(unittest.TestCase):
    def test_empty_history_still_frames_the_question(self):
        prompt = rewrite_prompt("What is photosynthesis?", [])
        self.assertIn("Previous Conversation:", prompt)
        self.assertIn("Current Question:\n\nWhat is photosynthesis?", prompt)
        self.assertIn(
            "Rewrite the current question into a complete standalone question.",
            prompt,
        )
        self.assertTrue(prompt.rstrip().endswith("Only return the rewritten question."))

    def test_history_lines_keep_role_content_and_order(self):
        history = [
            {"role": "user", "content": "Explain refraction."},
            {"role": "assistant", "content": "Refraction is the bending of light."},
        ]
        prompt = rewrite_prompt("Give an example.", history)
        first = prompt.index("user: Explain refraction.")
        second = prompt.index("assistant: Refraction is the bending of light.")
        question = prompt.index("Current Question:")
        self.assertLess(first, second)
        self.assertLess(second, question)

    def test_exactly_six_messages_are_all_kept(self):
        history = [{"role": "user", "content": f"turn-{i}"} for i in range(6)]
        prompt = rewrite_prompt("And then?", history)
        for i in range(6):
            self.assertIn(f"turn-{i}", prompt)

    def test_question_is_embedded_verbatim(self):
        question = "Why does the sky look blue, but sunsets look red?"
        prompt = rewrite_prompt(question, [{"role": "user", "content": "Hi"}])
        self.assertIn(question, prompt)


if __name__ == "__main__":
    unittest.main()

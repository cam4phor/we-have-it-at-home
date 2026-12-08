import getpass
import unittest

from wehave.scrub import scrub, snippet, window


class ScrubTests(unittest.TestCase):
    def test_scrubs_keys(self):
        for key in ("sk-ant-api03-AbC123xyz456defGHI789", "ghp_" + "a1B2" * 9, "AKIA" + "ABCDEFGHIJKLMNOP"):
            out = scrub(f"key {key} ok")
            self.assertNotIn(key, out)
            self.assertIn("[key]", out)
        self.assertNotIn("sk-ant", scrub("key sk-ant-api03-AbC123xyz456defGHI789 ok"))

    def test_scrubs_long_runs(self):
        out = scrub("tok " + "Ab1_-+/=" * 5 + " end")
        self.assertIn("[key]", out)

    def test_scrubs_email_and_digits(self):
        out = scrub("mail me@x.com 9876543210")
        self.assertNotIn("@", out)
        self.assertNotIn("9876543210", out)

    def test_scrubs_home_user(self):
        self.assertEqual(scrub(f"/Users/{getpass.getuser()}/code"), "~/code")

    def test_snippet_length(self):
        self.assertEqual(len(snippet("a" * 1000)), 200)
        self.assertEqual(snippet("x\n\n y"), "x y")

    def test_snippet_centred(self):
        text = "a" * 500 + "debug" + "b" * 495
        self.assertIn("debug", snippet(text, around=500))


    def test_mixed_case_letter_runs_masked(self):
        tok = "aGVsbGXbJsZEhlbGxvVybGRIZWxsbwQkZm"  # base64-like, letters only
        self.assertGreaterEqual(len(tok), 32)
        self.assertEqual(scrub(f"t {tok} e"), "t [key] e")
        self.assertEqual(scrub("x " + "a" * 40 + " y"), "x " + "a" * 40 + " y")
        self.assertEqual(scrub("x " + "B" * 40 + " y"), "x " + "B" * 40 + " y")
        word = "pneumonoultramicroscopicsilicovolcanoconiosis"
        self.assertEqual(scrub(word), word)
        path = "/Volumes/Work/Projects/SomeThing/Notes/Readme/Drafts"
        self.assertEqual(scrub(path), path)  # path parts are short, not a token
        self.assertEqual(len(snippet("a" * 1000)), 200)

    def test_window_drops_cut_words(self):
        text = "alpha secretpart beta gamma"
        self.assertEqual(window(text, 8, 22), (" beta ", 16))
        self.assertEqual(window(text, 0, 100), (text, 0))
        self.assertEqual(window("x" * 50, 5, 20), ("x" * 15, 5))  # plain run: cut, not masked
        self.assertEqual(window("aB3" * 50, 5, 20), ("[key]", 5))  # token-like run: masked

    def test_snippet_of_long_text_is_fast(self):
        import time
        t = time.monotonic()
        out = snippet("x" * 2_000_000)
        self.assertLess(time.monotonic() - t, 2)
        self.assertEqual(out, "x" * 200)
        self.assertEqual(snippet("y" * 5000, around=2500), "y" * 200)
        self.assertEqual(snippet("hi " + "x" * 2_000_000), "hi")
        key = "sk-ant-api03-" + "qR7" * 2000
        self.assertNotIn("qR7", snippet("start " + key + " tail", around=2000))

if __name__ == "__main__":
    unittest.main()

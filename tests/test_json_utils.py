"""Feature tests for the shared JSON parser extracted from the retired writer domain."""
import unittest

from vigil.json_utils import parse_json_object


class ParseJsonObjectTest(unittest.TestCase):
    def test_parses_fenced_json(self):
        self.assertEqual(parse_json_object('```json\n{"ok": true}\n```'),
                         {"ok": True})

    def test_parses_nested_object_after_prose(self):
        text = r'prefix {"a": {"b": "close } and escaped quote: \" yes"}} suffix'
        self.assertEqual(parse_json_object(text),
                         {"a": {"b": 'close } and escaped quote: " yes'}})

    def test_invalid_or_missing_object_returns_none(self):
        self.assertIsNone(parse_json_object("no JSON here"))
        self.assertIsNone(parse_json_object("{not json}"))


if __name__ == "__main__":
    unittest.main()

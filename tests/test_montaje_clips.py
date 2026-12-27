import unittest

from montaje_clips import parse_ai_order


class MultiClipOrderTests(unittest.TestCase):
    def test_accepts_complete_unique_order_and_keeps_reasons(self):
        order = parse_ai_order(
            {"order": [
                {"id": 3, "reason": "cierra la secuencia"},
                {"id": 1, "reason": "presenta el contexto"},
                {"id": 2, "reason": "desarrolla la acción"},
            ]},
            3,
        )
        self.assertEqual([item["id"] for item in order], [3, 1, 2])
        self.assertEqual(order[0]["reason"], "cierra la secuencia")

    def test_rejects_duplicate_ids(self):
        with self.assertRaisesRegex(ValueError, "exactamente una vez"):
            parse_ai_order(
                {"order": [{"id": 1}, {"id": 1}, {"id": 3}]},
                3,
            )

    def test_rejects_missing_ids(self):
        with self.assertRaisesRegex(ValueError, "exactamente una vez"):
            parse_ai_order({"order": [{"id": 1}, {"id": 3}]}, 3)

    def test_rejects_invalid_json(self):
        with self.assertRaisesRegex(ValueError, "JSON válido"):
            parse_ai_order("not json", 2)

    def test_rejects_out_of_range_ids(self):
        with self.assertRaisesRegex(ValueError, "exactamente una vez"):
            parse_ai_order({"order": [{"id": 1}, {"id": 4}]}, 2)


if __name__ == "__main__":
    unittest.main()

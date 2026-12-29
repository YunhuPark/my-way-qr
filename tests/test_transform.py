"""실제 AI 호출 없이 HTTP 경계와 변환 결과의 무결성을 검증한다."""
import copy
import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import main


RAW = "1. 메뉴 선택\n커피 1,000원\n차 1,000원\n할인 -500원\n결제하세요"


def scenario():
    return {
        "title": "메뉴 고르기",
        "steps": [{"q": {"t": "메뉴 선택", "e": "메뉴 고르기"}, "opts": [
            {"t": "커피 1,000원", "e": "커피 1000원", "staff": False},
            {"t": "차 1,000원", "e": "차 1000원", "staff": False},
            {"t": "할인 -500원", "e": "할인 -500원", "staff": True},
        ]}],
        "final": {"t": "결제하세요", "e": "돈을 내세요"},
        "notes": ["메뉴 이름을 쉽게 썼어요."],
    }


class TransformTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def post(self, value, raw=RAW):
        with patch.object(main, "_ask", return_value=json.dumps(value, ensure_ascii=False)):
            return self.client.post("/api/transform", json={"text": raw})

    def test_valid_transform_keeps_discounts_and_staff_booleans(self):
        response = self.post(scenario())
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["checks"]["numbers_ok"])
        self.assertTrue(data["checks"]["originals_ok"])
        self.assertIs(data["scenario"]["steps"][0]["opts"][0]["staff"], False)
        self.assertIs(data["scenario"]["steps"][0]["opts"][2]["staff"], True)

    def test_malformed_containers_fail_without_server_error(self):
        for field, value in [("steps", None), ("steps", {}), ("steps", []), ("steps", [None]),
                             ("notes", "설명"), ("notes", {}), ("notes", 5), ("notes", [False]),
                             ("final", None), ("final", "완료"), ("title", {}), ("title", "")]:
            with self.subTest(field=field, value=value):
                sc = scenario()
                sc[field] = value
                self.assertEqual(self.post(sc).status_code, 502)

    def test_bad_step_or_option_is_not_silently_dropped(self):
        for value in [None, "옵션", 4, {}, {"t": "커피 1,000원"},
                      {"t": {}, "e": "커피", "staff": False}]:
            with self.subTest(value=value):
                sc = scenario()
                sc["steps"][0]["opts"].append(value)
                self.assertEqual(self.post(sc).status_code, 502)
        sc = scenario()
        sc["steps"].append(None)
        self.assertEqual(self.post(sc).status_code, 502)

    def test_options_require_a_nonempty_list(self):
        for value in [None, "커피", 1, {}, []]:
            with self.subTest(value=value):
                sc = scenario()
                sc["steps"][0]["opts"] = value
                self.assertEqual(self.post(sc).status_code, 502)

    def test_staff_must_be_an_actual_boolean(self):
        for value in ["false", "true", 0, 1, None, [], {}]:
            with self.subTest(value=value):
                sc = scenario()
                sc["steps"][0]["opts"][0]["staff"] = value
                self.assertEqual(self.post(sc).status_code, 502)

    def test_pair_requires_two_nonempty_strings(self):
        for key in ["t", "e"]:
            for value in [None, False, 1000, [], {}, "", "  ", "x" * 201]:
                with self.subTest(key=key, value=value):
                    sc = scenario()
                    sc["steps"][0]["q"][key] = value
                    self.assertEqual(self.post(sc).status_code, 502)

    def test_limits_reject_instead_of_truncating(self):
        cases = []
        sc = scenario(); sc["steps"] *= 13; cases.append(sc)
        sc = scenario(); sc["steps"][0]["opts"] *= 3; cases.append(sc)
        sc = scenario(); sc["title"] = "가" * 41; cases.append(sc)
        sc = scenario(); sc["notes"] *= 6; cases.append(sc)
        sc = scenario(); sc["notes"] = ["가" * 141]; cases.append(sc)
        for sc in cases:
            with self.subTest(sc=sc):
                self.assertEqual(self.post(sc).status_code, 502)

    def test_missing_final_cannot_create_an_invented_completion(self):
        sc = scenario()
        del sc["final"]
        self.assertEqual(self.post(sc).status_code, 502)

    def test_changed_price_is_rejected_at_the_api_boundary(self):
        sc = scenario()
        sc["steps"][0]["opts"][0]["e"] = "커피 2000원"
        response = self.post(sc)
        self.assertEqual(response.status_code, 502)
        self.assertFalse(response.json()["checks"]["numbers_ok"])
        self.assertNotIn("scenario", response.json())

    def test_negative_discount_cannot_become_a_positive_charge(self):
        sc = scenario()
        sc["steps"][0]["opts"][2]["e"] = "할인 500원"
        self.assertEqual(self.post(sc).status_code, 502)

    def test_repeated_number_cannot_disappear_from_options(self):
        sc = scenario()
        del sc["steps"][0]["opts"][1]
        response = self.post(sc)
        self.assertEqual(response.status_code, 502)
        self.assertIn("1000", response.json()["checks"]["dropped_numbers"])

    def test_repeated_number_cannot_disappear_within_one_pair(self):
        sc = scenario()
        sc["steps"][0]["opts"][0] = {"t": "커피 1000원 1000원", "e": "커피 1000원", "staff": False}
        self.assertFalse(main._check_scenario(RAW, sc)["numbers_ok"])

    def test_invented_duplicate_option_is_rejected(self):
        sc = scenario()
        sc["steps"][0]["opts"].append(copy.deepcopy(sc["steps"][0]["opts"][0]))
        self.assertEqual(self.post(sc).status_code, 502)

    def test_option_order_cannot_change_even_when_numbers_are_identical(self):
        sc = scenario()
        opts = sc["steps"][0]["opts"]
        opts[0], opts[1] = opts[1], opts[0]
        response = self.post(sc)
        self.assertEqual(response.status_code, 502)
        self.assertTrue(response.json()["checks"]["numbers_ok"])
        self.assertFalse(response.json()["checks"]["options_order_ok"])

    def test_duplicate_option_without_numbers_is_rejected(self):
        sc = scenario()
        sc["steps"][0]["opts"] = [{"t": "카드", "e": "카드", "staff": False}] * 2
        response = self.post(sc, "메뉴 선택\n카드\n결제하세요")
        self.assertEqual(response.status_code, 502)
        self.assertFalse(response.json()["checks"]["options_order_ok"])

    def test_original_text_must_come_from_input_even_without_numbers(self):
        sc = scenario()
        sc["final"] = {"t": "신분증을 제출하세요", "e": "신분증을 주세요"}
        response = self.post(sc)
        self.assertEqual(response.status_code, 502)
        self.assertTrue(response.json()["checks"]["numbers_ok"])
        self.assertFalse(response.json()["checks"]["originals_ok"])

    def test_decimal_at_start_of_input_is_not_a_list_number(self):
        sc = scenario()
        sc["steps"][0]["opts"] = [{"t": "1.5리터 물", "e": "1.5리터 물", "staff": False}]
        response = self.post(sc, "1.5리터 물\n메뉴 선택\n결제하세요")
        self.assertEqual(response.status_code, 200)

    def test_question_and_final_may_shorten_but_not_invent_numbers(self):
        sc = scenario()
        sc["final"] = {"t": "결제 2회 확인", "e": "돈 내기 확인"}
        raw = RAW.replace("결제하세요", "결제 2회 확인")
        self.assertEqual(self.post(sc, raw).status_code, 200)
        sc["final"]["e"] = "돈 내기 3회 확인"
        self.assertEqual(self.post(sc, raw).status_code, 502)

    def test_numeric_tokenization_preserves_multiplicity_and_separators(self):
        self.assertEqual(main._nums("1,000원 +1000원 −500원 1.5L"), {"1000": 2, "-500": 1, "1.5": 1})
        self.assertEqual(main._nums("1,2"), {"1": 1, "2": 1})

    def test_code_fenced_json_is_still_supported(self):
        reply = "```json\n" + json.dumps(scenario()) + "\n```"
        with patch.object(main, "_ask", return_value=reply):
            self.assertEqual(self.client.post("/api/transform", json={"text": RAW}).status_code, 200)

    def test_invalid_json_and_unavailable_ai_fail_cleanly(self):
        for reply, status in [("{invalid}", 502), ("[]", 502), ("null", 502), (None, 503)]:
            with self.subTest(reply=reply), patch.object(main, "_ask", return_value=reply):
                self.assertEqual(self.client.post("/api/transform", json={"text": RAW}).status_code, status)

    def test_invalid_input_never_reaches_ai(self):
        for text in [" ", "짧음", "가" * 1501]:
            with self.subTest(text=text), patch.object(main, "_ask") as ask:
                self.assertEqual(self.client.post("/api/transform", json={"text": text}).status_code, 400)
                ask.assert_not_called()


if __name__ == "__main__":
    unittest.main()

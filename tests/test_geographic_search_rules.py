import unittest

from service.domain import geographic_search


class GeographicRules(unittest.TestCase):
    def test_accents_and_street_punctuation_normalize(self):
        self.assertEqual(geographic_search.location("172B É. Rivière Rd"), (172, "e-riviere-rd"))

    def test_dictionary_resolves_multiple_languages_without_duplicate_topics(self):
        self.assertEqual(geographic_search.requested_topics("Hervir, bouillir, pérdida de presión"),
                         ["boil", "pressure"])

    def test_language_fallback_is_deterministic(self):
        self.assertEqual(geographic_search.select_language({"fr": "", "en": ""}, "es"), "en")
        self.assertEqual(geographic_search.select_language({"fr": ""}, "es"), "fr")

    def test_location_rejects_free_text_address(self):
        with self.assertRaises(ValueError):
            geographic_search.location("ask someone")

    def test_coverage_tests_district_and_numeric_boundaries(self):
        detail = {"district": "oak", "street": "main", "start": 11, "stop": 20}
        for number, expected in ((10, False), (11, True), (20, True), (21, False)):
            with self.subTest(number=number):
                query = {"district": "oak", "street": "main", "number": number}
                self.assertEqual(geographic_search.encompasses(detail, query), expected)
        self.assertFalse(geographic_search.encompasses(detail, {"district": "pine", "street": "main", "number": 12}))

    def test_narrow_coverage_breaks_equal_severity_tie(self):
        base = {"severity": "restriction", "confidence": 1, "translations": {"es": "Sí"}}
        broad = {"source": "a", "version": 4, "details": base | {"start": 0, "stop": 100}}
        narrow = {"source": "b", "version": 1, "details": base | {"start": 50, "stop": 53}}
        self.assertEqual(geographic_search.rank([broad, narrow], "es"), [narrow, broad])

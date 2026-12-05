"""Resolve old bills through service-point history and renumber corrections."""

from tests.business_support import DeskCase


class RenumberedPremises(DeskCase):
    """E Riviere Rd addresses with a small, effective-dated service registry.

    Notices are filed by door-number range so that a wrong resolution shows up
    as the wrong citation: ``at-172`` covers 170-175, ``at-180`` covers
    178-185.
    """

    def setUp(self):
        super().setUp()
        self.call("grant-desk", {"desk": "operator", "revision": 1,
                                 "allow": ["field"], "deny": []})
        self.question = {"address": "172 E. Rivière Rd", "district": "North Shore",
                         "question": "¿Debo hervir el agua?", "language": "es"}
        self.ask = {"desk": "operator", "at": 600000, "delivery": "delivery-b172",
                    "answer": "initial-response"}

    def notice(self, source, start, stop):
        self.call("publish-source", {
            "source": source, "version": 1, "caption": f"Bulletin {source}",
            "effective": 0, "expires": 750000, "audience": "field",
            "details": {"topic": "boil", "district": "north shore",
                        "street": "E Riviere Rd", "start": start, "stop": stop,
                        "severity": "restriction",
                        "translations": {"en": f"{source} notice",
                                         "es": f"aviso {source}"}}})

    def point(self, point, meter, address="172 E. Rivière Rd", start=0):
        return self.call("register-service-point", {
            "point": point, "meter": meter,
            "address": {"address": address, "district": "North Shore"},
            "start": start})

    def move(self, point, address, effective):
        return self.call("move-service-point", {
            "point": point, "effective": effective,
            "address": {"address": address, "district": "North Shore"}})

    def renumber(self, address, point, meter, effective, recorded, former=None):
        data = {"point": point, "meter": meter, "effective": effective,
                "at": recorded,
                "address": {"address": address, "district": "North Shore"}}
        if former is not None:
            data["former"] = {"address": former, "district": "North Shore"}
        return self.call("renumber-address", data)

    def lookup(self, at=600000, **patch):
        return self.call("lookup-advisories", {
            "desk": "operator", "at": at, "query": self.question | patch})

    def build(self, version=1, at=600000, **patch):
        return self.call("build-address-briefing", {
            **self.ask, "at": at, "version": version,
            "query": self.question | patch})

    def ids(self, result):
        return [citation["id"] for citation in result["citations"]]

    def arrange(self):
        """172 belongs to north-meter until 500, when it moves to 180.

        A late record, entered long after 300, gives 172 to a new point from
        300 and records that the outgoing point stands at 180.
        """
        self.notice("at-172", 170, 175)
        self.notice("at-180", 178, 185)
        self.point("north-meter", "METER-1")
        self.move("north-meter", "180 E. Rivière Rd", 500)
        self.renumber("172 E. Rivière Rd", "incoming", "METER-2", 300, 600100,
                      former="180 E. Rivière Rd")

    def test_bill_date_selects_the_point_that_owned_the_number_then(self):
        self.arrange()
        self.assertEqual(self.ids(self.lookup(bill_date=20)), ["at-180"])
        self.assertEqual(self.ids(self.lookup(bill_date=400)), ["at-172"])
        self.assertEqual(self.lookup(bill_date=400)["report"]["status"], "complete")

    def test_without_a_bill_date_only_agreeing_points_produce_a_briefing(self):
        self.arrange()
        # Two points have owned 172, and they now stand at 180 and 172, whose
        # notices differ.
        disagreement = self.lookup()
        self.assertEqual(disagreement["report"]["status"], "conflict")
        self.assertEqual(disagreement["citations"], [])
        self.assertEqual(self.build()["report"]["status"], "conflict")
        for channel in ("resident-bulletin", "utility-desk"):
            self.assertStatus(409, "queue-delivery", {
                **self.ask, "version": 1, "channel": channel,
                "delivery": f"blocked-{channel}"})

    def test_without_a_bill_date_agreeing_points_produce_the_shared_briefing(self):
        self.notice("wide", 170, 185)
        self.point("north-meter", "METER-1")
        self.move("north-meter", "176 E. Rivière Rd", 500)
        self.renumber("172 E. Rivière Rd", "incoming", "METER-2", 300, 600100,
                      former="176 E. Rivière Rd")
        # Both possible current locations (176 and 172) fall inside "wide", so
        # the decision and citations are identical and the briefing may issue.
        result = self.lookup()
        self.assertEqual(result["report"]["status"], "complete")
        self.assertEqual(self.ids(result), ["wide"])
        self.assertEqual(self.build()["summary"]["lines"], ["boil: aviso wide [wide]"])

    def test_late_renumber_stops_unverified_bill_dated_briefings(self):
        self.arrange()
        built = self.build(bill_date=400)
        self.assertEqual(self.ids(built), ["at-172"])
        self.renumber("172 E. Rivière Rd", "incoming-2", "METER-3", 450, 600200,
                      former="190 E. Rivière Rd")
        self.assertStatus(410, "read-answer", {**self.ask, "version": 1,
                                               "query": self.question | {"bill_date": 400}})

    def test_verified_meter_follows_the_original_point_through_a_renumber(self):
        self.arrange()
        # A 400-dated bill for 172 now belongs to "incoming" at 172, but the
        # verified meter pins the original point, which stands at 180.
        self.assertEqual(self.ids(self.lookup(bill_date=400)), ["at-172"])
        self.assertEqual(self.ids(self.lookup(bill_date=400, meter="METER-1")), ["at-180"])
        self.assertEqual(self.ids(self.build(version=1, bill_date=400, meter="METER-1")),
                         ["at-180"])

    def test_corrected_delivery_requires_a_rebuilt_preview(self):
        self.arrange()
        self.build(bill_date=400)
        self.call("queue-delivery", {**self.ask, "version": 1,
                                     "channel": "resident-bulletin"})
        stale = self.call("preview-delivery", self.ask)
        self.renumber("172 E. Rivière Rd", "incoming-2", "METER-3", 450, 600200,
                      former="190 E. Rivière Rd")
        error = self.assertStatus(410, "acknowledge-delivery",
                                  {**self.ask, "fingerprint": stale["fingerprint"]})
        self.assertEqual(error.code, "answer_stale")
        self.assertEqual(self.call("delivery-history", {"desk": "operator", "at": 600000})
                         ["deliveries"][0]["state"], "pending")

    def test_unaffected_delivery_still_acknowledges_after_a_correction(self):
        self.arrange()
        self.build(bill_date=400, meter="METER-1")
        self.call("queue-delivery", {**self.ask, "version": 1,
                                     "channel": "resident-bulletin"})
        preview = self.call("preview-delivery", self.ask)
        # The correction changes 172, not the original point's home at 180.
        self.renumber("172 E. Rivière Rd", "incoming-2", "METER-3", 450, 600200,
                      former="190 E. Rivière Rd")
        acknowledged = self.call("acknowledge-delivery",
                                 {**self.ask, "fingerprint": preview["fingerprint"]})
        self.assertEqual(acknowledged["state"], "sent")

    def test_resolution_lists_the_dated_and_all_possible_points(self):
        self.arrange()
        dated = self.call("resolve-address", {
            "address": {"address": "172 E. Rivière Rd", "district": "North Shore"},
            "bill_date": 400, "at": 600000})
        self.assertEqual([point["point"] for point in dated["candidates"]], ["incoming"])
        undated = self.call("resolve-address", {
            "address": {"address": "172 E. Rivière Rd", "district": "North Shore"},
            "at": 600000})
        self.assertEqual([point["point"] for point in undated["candidates"]],
                         ["incoming", "north-meter"])
        self.assertFalse(undated["agreement"])

    def test_unregistered_address_still_searches_as_given(self):
        self.notice("at-172", 170, 175)
        result = self.lookup()
        self.assertEqual(self.ids(result), ["at-172"])

    def test_point_without_a_known_current_location_blocks_the_briefing(self):
        self.arrange()
        # The outgoing point leaves 180 for 190, then loses 190 too, so today
        # its notices cannot be verified at all.
        self.move("north-meter", "190 E. Rivière Rd", 550)
        self.renumber("190 E. Rivière Rd", "third", "METER-3", 560, 600200)
        result = self.lookup()
        self.assertEqual(result["report"]["status"], "unknown")
        self.assertEqual(result["citations"], [])

    def test_unknown_meter_and_meter_reuse_are_rejected(self):
        self.arrange()
        self.assertStatus(422, "lookup-advisories",
                          {"desk": "operator", "at": 600000,
                           "query": self.question | {"meter": "METER-9"}})
        self.assertStatus(409, "register-service-point", {
            "point": "copycat", "meter": "METER-1",
            "address": {"address": "174 E. Rivière Rd", "district": "North Shore"},
            "start": 0})
        self.assertStatus(409, "register-service-point", {
            "point": "duplicate", "meter": "METER-4",
            "address": {"address": "172 E. Rivière Rd", "district": "North Shore"},
            "start": 0})

    def test_point_history_exposes_effective_and_recorded_dates(self):
        self.arrange()
        history = self.call("service-point-history", {"point": "north-meter"})
        periods = [(row["start"], row["stop"], row["recorded"]) for row in history["addresses"]]
        self.assertEqual(periods, [(0, 300, 0), (300, 500, 600100), (500, None, 500)])

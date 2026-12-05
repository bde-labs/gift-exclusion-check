import contextlib
import io
import json
import os
import unittest
from datetime import date
from fractions import Fraction
from typing import Any, Dict, List, Optional, Tuple

from gift_exclusion_check.checks import evaluate
from gift_exclusion_check.cli import main
from gift_exclusion_check.model import Donor, Election, InputError, Ledger, Spouse, load_ledger
from gift_exclusion_check.rules import FIGURES, NORMAL, annual, basic, cap, credit, estate_inclusion, noncitizen, plan, year_calc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPOUSE = {"id": "Sam", "us_citizen": True, "citizen_or_resident": True, "married_from": "2015-01-01"}


def path(name: str) -> str:
    return os.path.join(ROOT, "samples", name)


def gift(when: str, donee: str, kind: str, amount: str, paid: str = "donee", relation: str = "other", **kw: Any) -> Dict[str, Any]:
    d: Dict[str, Any] = {"date": when, "donee": donee, "relation": relation, "kind": kind, "paid_to": paid, "amount": amount}
    d.update(kw)
    return d


def ledger(gifts: List[Dict[str, Any]], splits: Optional[List[int]] = None, elections: Optional[List[Dict[str, Any]]] = None, stated: Optional[Dict[str, Any]] = None,
           spouse: Optional[Dict[str, Any]] = None, death: Optional[str] = None) -> Ledger:
    donor: Dict[str, Any] = {"id": "Pat", "citizen_or_resident": True}
    if death is not None:
        donor["date_of_death"] = death
    o: Dict[str, Any] = {"donor": donor, "split_years": splits or [], "gifts": gifts, "qtp_elections": elections or [], "stated": stated or {}}
    if spouse is not None:
        o["spouse"] = spouse
    return load_ledger(json.dumps(o).encode("utf-8"))


def lines(led: Ledger) -> List[str]:
    return [f.line("x") for f in evaluate(led)]


def problems(out: List[str]) -> List[str]:
    return [x for x in out if " error: " in x or " warn: " in x]


def has(out: List[str], text: str) -> bool:
    return any(text in x for x in out)


def year_stated(per: Dict[str, str], total: str, used: str) -> Dict[str, Any]:
    return {"per_donee_taxable": per, "total_taxable": total, "credit_used": used}


def run_cli(args: List[str]) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(args)
    return code, out.getvalue(), err.getvalue()


def load_sample(name: str) -> Ledger:
    with open(path(name), "rb") as fh:
        return load_ledger(fh.read())


class GiftExclusionTests(unittest.TestCase):
    def test_rev_proc_table_2025_2027(self) -> None:
        self.assertEqual(FIGURES, {2025: (19000, 190000, 13990000), 2026: (19000, 194000, 15000000), 2027: (20000, 201000, 15480000)})
        self.assertEqual([annual(y) for y in (2025, 2026, 2027)], [19000, 19000, 20000])
        self.assertEqual([noncitizen(y) for y in (2025, 2026, 2027)], [190000, 194000, 201000])
        self.assertEqual([basic(y) for y in (2025, 2026, 2027)], [13990000, 15000000, 15480000])

    def test_credit_2001c_5541800_5945800_6137800(self) -> None:
        self.assertEqual([credit(y) for y in (2025, 2026, 2027)], [5541800, 5945800, 6137800])

    def test_pat_example_24000_then_19000(self) -> None:
        led = load_sample("ledger.json")
        self.assertEqual(year_calc(led, 2025, NORMAL)["Max"], (24000, 5000))
        self.assertEqual(year_calc(led, 2026, NORMAL)["Max"], (19000, 0))
        self.assertEqual(year_calc(led, 2026, NORMAL)["Alex"], (20000, 1000))
        self.assertEqual(problems(lines(led)), [])

    def test_split_then_elect_200000_gives_5000_each(self) -> None:
        gifts = [gift("2026-05-01", "Gina", "qtp", "200000", "qtp")]
        election = [{"year": 2026, "donee": "Gina", "elected_amount": "95000"}]
        led = ledger(gifts, [2026], election, {"2026": year_stated({"Gina": "5000"}, "5000", "900")}, SPOUSE)
        p = plan(led, led.elections[0], NORMAL)
        self.assertEqual((p.contribution, p.allowed, p.excess, p.fifth), (100000, 95000, 5000, 19000))
        self.assertEqual(year_calc(led, 2026, NORMAL)["Gina"], (24000, 5000))
        self.assertEqual(problems(lines(led)), [])

    def test_partial_split_flagged(self) -> None:
        gifts = [gift("2026-04-01", "Ann", "cash", "30000"), gift("2026-04-02", "Bob", "cash", "40000")]
        good = {"2026": year_stated({"Bob": "1000"}, "1000", "180")}
        self.assertEqual(problems(lines(ledger(gifts, [2026], None, good, SPOUSE))), [])
        bad = {"2026": year_stated({"Bob": "21000"}, "1000", "180")}
        out = lines(ledger(gifts, [2026], None, bad, SPOUSE))
        self.assertTrue(has(out, "x 2026 split-year error: partial split: gifts to Bob are not split, but a split year splits every gift: expected 1000, stated 21000"))
        self.assertEqual(len(problems(out)), 1)
        self.assertTrue(has(lines(ledger(gifts, [2026], None, None, dict(SPOUSE, citizen_or_resident=False))), "split gifts are not valid: the spouse is not a citizen or resident"))

    def test_noncitizen_spouse_200000_2026_vs_2027(self) -> None:
        sp = dict(SPOUSE, us_citizen=False)
        for when, want in (("2026-03-01", 6000), ("2027-03-01", 0)):
            led = ledger([gift(when, "Sam", "cash", "200000", relation="spouse")], None, None, None, sp)
            self.assertEqual(year_calc(led, int(when[:4]), NORMAL)["Sam"][1], want)
        citizen = ledger([gift("2026-03-01", "Sam", "cash", "200000", relation="spouse")], None, None, None, SPOUSE)
        self.assertEqual(year_calc(citizen, 2026, NORMAL)["Sam"], (200000, 0))
        used = ledger([gift("2026-03-01", "Sam", "cash", "200000", relation="spouse")], None, None, {"2026": year_stated({"Sam": "0"}, "0", "0")}, dict(SPOUSE, us_citizen=False))
        self.assertTrue(has(lines(used), "x 2026 annual-exclusion error: Sam: figures for 2027 used in 2026: expected 6000, stated 0"))

    def test_tuition_to_student_11000_taxable(self) -> None:
        led = ledger([gift("2026-08-01", "Zoe", "tuition", "30000")], None, None, {"2026": year_stated({"Zoe": "0"}, "0", "0")})
        self.assertEqual(year_calc(led, 2026, NORMAL)["Zoe"], (30000, 11000))
        self.assertTrue(has(lines(led), "x 2026 direct-payment error: Zoe: tuition, medical or 529 items treated as unlimited: expected 11000, stated 0"))
        paid = ledger([gift("2026-08-01", "Zoe", "tuition", "30000", "institution")], None, None, {"2026": year_stated({}, "0", "0")})
        self.assertEqual(problems(lines(paid)), [])
        med = ledger([gift("2026-08-01", "Zoe", "medical", "30000", "provider", reimbursed="25000")])
        self.assertEqual(year_calc(med, 2026, NORMAL)["Zoe"][1], 6000)

    def test_qtp_cap_uses_contribution_year(self) -> None:
        self.assertEqual((cap(2026, NORMAL), cap(2027, NORMAL)), (95000, 100000))
        gifts = [gift("2027-06-01", "Max", "qtp", "100000", "qtp")]
        election = [{"year": 2027, "donee": "Max", "elected_amount": "100000"}]
        self.assertEqual(problems(lines(ledger(gifts, None, election, {"2027": year_stated({}, "0", "0")}))), [])
        wrong = {"2027": year_stated({"Max": "4000"}, "4000", "720")}
        out = lines(ledger(gifts, None, election, wrong))
        self.assertTrue(has(out, "x 2027 qtp-election error: Max: the 5x cap uses the 2025 or 2026 exclusion, the cap year is the contribution year: expected 0, stated 4000"))
        small = ledger([gift("2026-06-01", "Max", "qtp", "19000", "qtp")], None, [{"year": 2026, "donee": "Max", "elected_amount": "19000"}])
        self.assertTrue(has(lines(small), "do not exceed the annual exclusion 19000, so no election applies"))
        over = ledger([gift("2026-06-01", "Max", "qtp", "120000", "qtp")], None, [{"year": 2026, "donee": "Max", "elected_amount": "120000"}])
        self.assertTrue(has(lines(over), "elected 120000 is above the cap 95000"))

    def test_death_recapture_38000_57000_0(self) -> None:
        gifts = [gift("2025-03-01", "Max", "qtp", "95000", "qtp")]
        election = [{"year": 2025, "donee": "Max", "elected_amount": "95000"}]
        got = [estate_inclusion(ledger(gifts, None, election, None, None, d)) for d in ("2027-06-30", "2026-12-31", "2029-01-01")]
        self.assertEqual(got, [38000, 57000, 0])
        led = ledger(gifts, None, election, {"estate_inclusion_qtp": "38000"}, None, "2027-06-30")
        self.assertEqual([x for x in problems(lines(led)) if "estate" in x], [])
        wrong = ledger(gifts, None, election, {"estate_inclusion_qtp": "95000"}, None, "2027-06-30")
        self.assertTrue(has(lines(wrong), "x - qtp-election error: estate_inclusion_qtp: expected 38000, stated 95000"))

    def test_qtp_fifths_stop_after_year_of_death(self) -> None:
        gifts = [
            gift("2025-03-01", "Max", "qtp", "95000", "qtp"),
            gift("2026-03-01", "Max", "qtp", "95000", "qtp"),
        ]
        elections = [
            {"year": 2025, "donee": "Max", "elected_amount": "95000"},
            {"year": 2026, "donee": "Max", "elected_amount": "95000"},
        ]
        led = ledger(gifts, None, elections, {"estate_inclusion_qtp": "133000"}, None, "2026-12-31")
        self.assertEqual(year_calc(led, 2025, NORMAL)["Max"], (19000, 0))
        self.assertEqual(year_calc(led, 2026, NORMAL)["Max"], (38000, 19000))
        self.assertEqual(year_calc(led, 2027, NORMAL), {})
        self.assertEqual(estate_inclusion(led), 133000)
        out = lines(led)
        self.assertEqual(problems(out), [])
        self.assertFalse(any(line.startswith("x 2027 ") for line in out))
        bad_stated = ledger(
            gifts, None, elections,
            {"2027": year_stated({"Max": "18000"}, "18000", "3940"), "estate_inclusion_qtp": "133000"},
            None, "2026-12-31",
        )
        bad_out = lines(bad_stated)
        self.assertTrue(has(bad_out, "x 2027 annual-exclusion error: Max: taxable gifts expected 0, stated 18000"))
        self.assertTrue(has(bad_out, "x 2027 annual-exclusion error: total_taxable: expected 0, stated 18000"))

    def test_split_only_year_validated_without_gifts_or_stated(self) -> None:
        led_no_spouse = ledger([], [2026])
        out = lines(led_no_spouse)
        self.assertTrue(has(out, "x 2026 split-year error: split gifts are not valid: the ledger has no spouse; the year is computed without splitting"))
        self.assertEqual(len(problems(out)), 1)
        led_with_spouse = ledger([], [2026], spouse=SPOUSE)
        out_ok = lines(led_with_spouse)
        self.assertEqual(problems(out_ok), [])
        self.assertTrue(has(out_ok, "x 2026 split-year info: split year: 0 third-party gifts are halved on the donor's return"))

    def test_post_death_split_year_and_election_rejected(self) -> None:
        with self.assertRaises(InputError):
            ledger([], [2026], spouse=SPOUSE, death="2025-12-31")
        with self.assertRaises(InputError):
            ledger([], None, [{"year": 2026, "donee": "Max", "elected_amount": "95000"}], death="2025-12-31")
        same_year = ledger([], [2025], spouse=SPOUSE, death="2025-12-31")
        self.assertEqual(problems(lines(same_year)), [])
        direct = Ledger(
            Donor("Pat", True, date(2025, 12, 31)),
            Spouse("Sam", True, True, date(2015, 1, 1), None, False),
            [2026],
            [],
            [Election(2026, "Max", Fraction(95000), True, False)],
            {},
            None,
        )
        direct_out = lines(direct)
        self.assertTrue(has(direct_out, "x 2026 split-year error: split gifts are not valid: the donor died before the year"))
        self.assertTrue(has(direct_out, "x 2026 qtp-election error: election for Max: contributions 0 do not exceed the annual exclusion 19000, so no election applies"))

    def test_float_input_exit_2(self) -> None:
        code, out, err = run_cli([path("float.json")])
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "error: %s: a float literal is not allowed; use a decimal string" % path("float.json") + chr(10))
        self.assertEqual(run_cli(["--bogus"])[0], 2)
        with self.assertRaises(InputError):
            ledger([gift("2024-01-01", "Ann", "cash", "1")])
        with self.assertRaises(InputError):
            ledger([gift("2026-01-01", "Ann", "tuition", "1", "qtp")])

    def test_cli_clean_sample_exit_0(self) -> None:
        code, out, err = run_cli([path("ledger.json")])
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith("files: 1, errors: 0, warnings: 0" + chr(10)))

    def test_cli_bad_sample_exit_1(self) -> None:
        code, out, err = run_cli([path("bad_ledger.json")])
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(out.endswith("files: 1, errors: 5, warnings: 1" + chr(10)))


if __name__ == "__main__":
    unittest.main()

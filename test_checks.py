"""Re-run all checks with python3 -m unittest -v test_checks."""
from io import StringIO
import csv
import json
from pathlib import Path
import unittest

from inspect_parts import audit, audit_case, inspect_bom, inspect_sensor, policy_from


BASE = Path(__file__).resolve().parent
BOM = "MPN,Manufacturer,Quantity,Reference Designators\n"
HEADER = "timestamp_utc,sensor_id,value,unit,quality\r\n"
RULES = '{"A":{"unit":"mV","min":-1.75,"max":1.75,"max_gap_seconds":60},' \
        '"B":{"unit":"K","min":0,"max":500,"max_gap_seconds":90}}'


def codes(result):
    return [(x["row"],x["code"]) for x in result["issues"]]


def run_sensor(text):
    return inspect_sensor(StringIO(HEADER+text),policy_from(StringIO(RULES)))


class Components(unittest.TestCase):
    def test_all_conditions(self):
        r = inspect_bom(StringIO(BOM+'P,"company, lab",2,"U1,U2"\r\n'
                                 'P,,1,u2\r\n,company,-2,J1\r\nshort,row\n'))
        self.assertEqual(r["row_count"],4)
        self.assertEqual(codes(r),[
            (3,"REPEATED_MPN"),(3,"MISSING_MANUFACTURER"),(3,"DUPLICATE_REFERENCE"),
            (4,"MISSING_MPN"),(4,"INVALID_QUANTITY"),(5,"FIELD_COUNT_MISMATCH")])
        self.assertEqual(r["issues"][0]["severity"],"warning")

    def test_aliases_delimiters_and_escaped_quotes(self):
        for sep in ",;\t":
            with self.subTest(sep=ord(sep)):
                buf=StringIO()
                out=csv.writer(buf,delimiter=sep)
                out.writerow(["REFDES","Count","Maker","Mfr. P/N","info"])
                out.writerow(["R1 R2","2",'The "C" Company, Ltd.',"Y","a\nb"])
                out.writerow(["R3","1","Test","Z",""])
                self.assertEqual(inspect_bom(StringIO(buf.getvalue())),dict(row_count=2,issues=[]))

    def test_trim_and_no_code_execution(self):
        r=inspect_bom(StringIO(BOM+'=1+1,lab,+123,R4\n   ,"",1.4,A1'))
        self.assertEqual(codes(r),[(3,"MISSING_MPN"),(3,"MISSING_MANUFACTURER"),(3,"INVALID_QUANTITY")])

    def test_empty(self):
        self.assertEqual(inspect_bom(StringIO(BOM)),dict(row_count=0,issues=[]))

    def test_negative_values_and_zero(self):
        for q in ["-1","0","000","","-0","+0","nope","2.5","1e3"]:
            self.assertEqual(codes(inspect_bom(StringIO(BOM+f"Q,Lab,{q},R3"))),[(2,"INVALID_QUANTITY")])

    def test_missing_column_rejected(self):
        with self.assertRaises(ValueError):
            inspect_bom(StringIO("MPN,Qty\n1,1\n"))


class Sensors(unittest.TestCase):
    def test_valid_leap_day_utc_and_fractional_limits(self):
        r=run_sensor("2024-02-29T23:59:00Z,A,-1.75,mV,GOOD\n"
                     "2024-03-01T00:00:00Z,A,1.7500,mV,GOOD\n"
                     "2024-03-01T00:00:01Z,A,1.75000000000000000000000000000001,mV,GOOD")
        self.assertEqual(codes(r),[(4,"OUT_OF_RANGE")])

    def test_duplicates_across_sensors_and_independent_gaps(self):
        r=run_sensor("2024-05-01T00:00:00Z,A,0,mV,GOOD\n"
                     "2024-05-01T00:00:00Z,B,1e2,K,GOOD\n"
                     "2024-05-01T00:01:01Z,A,0,mV,GOOD\n"
                     "2024-05-01T00:01:30Z,B,1e2,K,GOOD\n"
                     "2024-05-01T00:00:00Z,A,0,mV,GOOD\n"
                     "2024-05-01T00:02:00Z,A,0,mV,GOOD\n")
        self.assertEqual(codes(r),[(4,"STALE_GAP"),(6,"DUPLICATE_TIMESTAMP"),(6,"OUT_OF_ORDER")])

    def test_malformed_csv_does_not_change_state(self):
        r=run_sensor("2024-01-02T00:00:00Z,A,1,mV\n"
                     "2024-01-01T00:00:00Z,A,1,mV,GOOD\n")
        self.assertEqual((r["row_count"],codes(r)),(2,[(2,"FIELD_COUNT_MISMATCH")]))
        with self.assertRaises(csv.Error):
            run_sensor('2024-01-01T00:00:00Z,"A,1,mV,GOOD\n')

    def test_values(self):
        for v in ["inf","Nan","-Infinity","1_500","2 mV","","---","0x21"]:
            self.assertEqual(codes(run_sensor(f"2025-02-01T01:00:00Z,A,{v},mV,GOOD")),[(2,"INVALID_VALUE")])

    def test_exponent_overflow_is_local_to_row(self):
        for exponent in ("999999999999999999999","-999999999999999999999"):
            with self.subTest(exponent=exponent):
                r=run_sensor(f"2025-02-01T01:00:00Z,A,1e{exponent},mV,GOOD\n"
                             "2025-02-01T01:00:01Z,A,2,mV,GOOD\n")
                self.assertEqual(r["row_count"],2)
                self.assertEqual(codes(r),[(2,"INVALID_VALUE"),(3,"OUT_OF_RANGE")])

    def test_policy(self):
        for data in ["{}","[]",'{"A":{}}',RULES.replace("60","-1"), RULES.replace("60","true"),
                     RULES.replace("-1.75","2"),RULES.replace("-1.75","NaN"),RULES.replace('"B"', '"A"')]:
            with self.assertRaises(ValueError):
                policy_from(StringIO(data))

    def test_ts(self):
        for t in ["2025-02-29T01:00:00Z","2024-02-30T01:00:00Z","2023-01-01T12:01:60Z",
                  "2024-02-01T01:02:03.123Z","2024-02-01T01:02:03+01:00","2024-2-1T1:1:1Z"]:
            self.assertEqual(codes(run_sensor(t+",B,300,K,GOOD")),[(2,"INVALID_TIMESTAMP")])

    def test_all_codes_with_quoted_ids(self):
        with (BASE/"readings.csv").open(newline="") as readings,(BASE/"policy.json").open() as cfg:
            report=inspect_sensor(readings,policy_from(cfg))
        self.assertEqual(codes(report),[
            (4,"OUT_OF_RANGE"),(4,"STALE_GAP"),(5,"DUPLICATE_TIMESTAMP"),(5,"BAD_QUALITY"),
            (6,"UNIT_MISMATCH"),(6,"BAD_QUALITY"),(7,"OUT_OF_ORDER"),(8,"INVALID_TIMESTAMP"),
            (8,"UNKNOWN_SENSOR"),(8,"INVALID_VALUE"),(8,"BAD_QUALITY")])
        self.assertEqual([i["row"] for i in report["issues"] if i["severity"]=="warning"],[4,5,6])
        self.assertEqual(len({i["code"] for i in report["issues"]}),9)


class Audit(unittest.TestCase):
    def test_six_and_all_labels(self):
        data=json.loads((BASE/"audit-demo.json").read_text())
        results=audit(data)["benchmark_answers"]
        self.assertEqual([r["issues"] for r in results],[
            [],["missing_mpn"],["invalid_quantity","quantity_mismatch"],["quantity_mismatch"],
            ["duplicate_reference"],["missing_reference","quantity_mismatch"]])
        self.assertEqual(audit(data),audit({"data":data}))

    def test_no_cross_case_leaks(self):
        x={"case_id":"x","rows":[{"refs":"R1,R1","mpn":"1","quantity":2}]}
        self.assertEqual(audit_case(x)["issues"],[])
        self.assertEqual(audit_case(x)["issues"],[])

    def test_issue_set(self):
        x={"case_id":"z","rows":[{"refs":" , ","mpn":" ","quantity":0},
                                  {"refs":"C1, ,C2","mpn":"X","quantity":3},
                                  {"refs":"C2","mpn":"Y","quantity":1}]}
        self.assertEqual(len(audit_case(x)["issues"]),5)

    def test_distinct_ids(self):
        with self.assertRaises(ValueError):
            audit([{"case_id":"x","rows":[]}]*6)


if __name__=="__main__":
    unittest.main()

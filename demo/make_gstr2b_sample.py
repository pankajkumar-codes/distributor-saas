"""Builds demo/samples/gstr2b-sample.json, a GSTR-2B JSON for trying GSTR-2B matching (#597) in the demo, and the test
fixture app/src/app/modules/imports/tests/fixtures/gstr2b/sample-072026.json. Everything is made up: invented GSTINs
(DEMO in the middle, so they belong to nobody), invented numbers and amounts. Nothing comes from a real GSTR-2B.

    python demo/make_gstr2b_sample.py 19DEMOA1234A1Z5 demo/samples/gstr2b-sample.json
    python demo/make_gstr2b_sample.py 19AAPFU0939F1ZS app/src/app/modules/imports/tests/fixtures/gstr2b/sample-072026.json
"""

import json
import sys

def inv(num, dt, tx, c=None, i=None, **kw):
    d = {"inum": num, "typ": "R", "dt": dt, "val": 0, "pos": "19", "rev": "N", "itcavl": "Y", "rsn": "", "diffprcnt": 1,
         "srctyp": "Upload", "txval": tx, "igst": i or 0, "cgst": c or 0, "sgst": c or 0, "cess": 0}
    d["val"] = round(tx + (i or 0) + 2 * (c or 0), 2)
    d.update(kw)
    return d
def build(gstin):
    return {"chksum": "masked", "data": {
        "gstin": gstin, "rtnprd": "072026", "version": "1.0", "gendt": "14-08-2026",
        "docdata": {
            "b2b": [
                {"ctin": "19DEMOS1111S1Z1", "trdnm": "Sample Supplier One", "supprd": "072026", "supfildt": "11-08-2026",
                 "inv": [inv("SUP-1", "03-07-2026", 300, c=27), inv("SUP/0042", "10-07-2026", 1000, c=90)]},
                {"ctin": "19DEMOS1111S1Z1", "trdnm": "Sample Supplier One", "supprd": "072026", "supfildt": "11-08-2026",
                 "inv": [inv("SUP-9", "12-07-2026", 500, c=45, rev="Y")]},
                {"ctin": "07DEMOT2222T1Z2", "trdnm": "Sample Supplier Two", "supprd": "072026", "supfildt": "10-08-2026",
                 "inv": [inv("DL-77", "15-07-2026", 2000, i=360), inv("DL-78", "16-07-2026", 100, c=9, itcavl="N", rsn="P")]},
            ],
            "cdnr": [
                {"ctin": "19DEMOS1111S1Z1", "trdnm": "Sample Supplier One", "supprd": "072026", "supfildt": "11-08-2026",
                 "nt": [{"ntnum": "CN-1", "typ": "C", "suptyp": "R", "dt": "20-07-2026", "val": 118, "pos": "19", "rev": "N",
                         "itcavl": "Y", "rsn": "", "diffprcnt": 1, "srctyp": "Upload", "txval": 100, "igst": 0, "cgst": 9, "sgst": 9, "cess": 0}]},
            ],
            "b2ba": [
                {"ctin": "19DEMOS1111S1Z1", "trdnm": "Sample Supplier One", "supprd": "072026", "supfildt": "11-08-2026",
                 "inv": [dict(inv("SUP-5", "05-06-2026", 400, c=36), oinum="SUP-05", oidt="05-06-2026")]},
            ],
            "impg": [{"refdt": "01-07-2026", "portcode": "INMAA1", "boenum": "1234567", "boedt": "01-07-2026", "txval": 1000, "igst": 180, "cess": 0}],
            "isd": [{"ctin": "19DEMOI3333I1Z3", "trdnm": "Sample ISD", "doclist": [{"doctyp": "ISD", "docnum": "ISD-1", "docdt": "05-07-2026", "igst": 10, "cgst": 0, "sgst": 0, "cess": 0}]}],
        }}}
if __name__ == "__main__":
    gstin, out = sys.argv[1], sys.argv[2]
    with open(out, "w") as f:
        json.dump(build(gstin), f, indent=1)

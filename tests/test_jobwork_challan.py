import unittest
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from flask import Flask
from mysql.connector import Error
from openpyxl import load_workbook

from routes.jobwork_challan import bp
from services.jobwork_challan import HEADERS, enrich_jobcards, extract_annexure, material_grade, report_data


LAYOUT = """--- ANNEXURE II ---
Chn No. : 0000027279
1. Item Code       Qty       Job Card NoDescription of Goods
    NAORC0000022   Outer Race of NHB 140 - d x 310 x 80   20.000 Nos. 0000118635
        Size:240x310x80
        Material: EN 20mncr5 200 X 128mm
        Forging Weight: 31.9 kg/pic
        Heat Treatment Weight: kg/pic
        HRC: 62\u00b12
        Forging Size: OD 323 X ID 227 X 90 TL
    NAORC0000022   Inner Ring of N7033 C - 220 x 285 x 96   2.000 Nos. 0000119441
        Size:220x285x96
2. Identification marks
3. Quantity   22.000
6. Date and time of issue    08/12/2026   Time : 09:36:00
7. Nature of processing / mfg required to be done   Forging,Forging
8. Factory / Place of processing mfg   Example Forge
                                       First address line
                                       Second address line
9. Expected duration
"""


def draft_from_layout(layout=LAYOUT):
    page = SimpleNamespace(extract_text=lambda **kwargs: layout)
    reader = SimpleNamespace(pages=[page], is_encrypted=False)
    with patch("services.jobwork_challan.PdfReader", return_value=reader):
        draft = extract_annexure(b"%PDF-test")
    return draft


class JobWorkChallanTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(TESTING=True, SECRET_KEY="test")
        self.app.register_blueprint(bp)
        self.client = self.app.test_client()

    def login(self, role="admin"):
        with self.client.session_transaction() as session:
            session.update(user_id=123, role=role)

    def test_extraction_keeps_repeated_item_codes_and_missing_details(self):
        draft = draft_from_layout()
        self.assertEqual(draft["header"]["party_name"], "Example Forge")
        self.assertEqual(draft["header"]["party_address"], "First address line\nSecond address line")
        self.assertEqual(draft["header"]["challan_no"], "0000027279")
        self.assertEqual(draft["header"]["date"], "2026-12-08")
        self.assertEqual(draft["header"]["processing_type"], "Forging")
        self.assertEqual(draft["declared_qty"], "22")
        self.assertEqual([row["jobcard_no"] for row in draft["rows"]], ["0000118635", "0000119441"])
        self.assertEqual([row["weight_per_pc"] for row in draft["rows"]], ["31.9", ""])
        self.assertEqual([row["hrc"] for row in draft["rows"]], ["62\u00b12", ""])
        self.assertEqual(draft["rows"][0]["model_size"], "NHB 140 \u2014 240 \u00d7 310 \u00d7 80")
        self.assertEqual(draft["rows"][0]["material"], "EN 20mncr5 200 X 128mm")
        self.assertEqual(draft["rows"][0]["material_source"], "EN 20mncr5 200 X 128mm")
        self.assertEqual(draft["rows"][1]["forging_size"], "")

    def test_material_grade_preserves_suffixes_and_ambiguous_source(self):
        examples = {
            "EN9 Round Bar 90 MM": "EN9",
            "EN19 Round Bar 140 MM": "EN19",
            "EN 20mncr5 200 \u00d7 128 mm": "EN 20MnCr5",
            "EN31 Round Bar 20 MM": "EN31",
            "EN 20MnCr5-4": "EN 20MnCr5-4",
            "EN9 +QT Round Bar 90 MM": "EN9 +QT",
            "EN9 possible substitute 90 MM": "EN9 possible substitute 90 MM",
        }
        for source, expected in examples.items():
            with self.subTest(source=source):
                self.assertEqual(material_grade(source), expected)

    def test_component_size_does_not_use_forging_size_or_incomplete_dimensions(self):
        draft = draft_from_layout(LAYOUT.replace("        Size:240x310x80\n", ""))
        self.assertEqual(draft["rows"][0]["model_size"], "NHB 140")
        self.assertEqual(draft["rows"][0]["component_size"], "")
        draft = draft_from_layout(LAYOUT.replace("NHB 140 - d x 310 x 80", "N7012 ID 70 x OD 110 - C"))
        self.assertEqual(draft["rows"][0]["model_size"], "N7012 \u2014 240 \u00d7 310 \u00d7 80")
        draft = draft_from_layout(LAYOUT.replace("NHB 140 - d x 310 x 80", "N7012 ID 70 x OD 110 - C")
                                 .replace("        Size:240x310x80\n", ""))
        self.assertEqual(draft["rows"][0]["model_size"], "N7012 \u2014 ID 70 \u00d7 OD 110")

    def test_incomplete_item_stays_in_draft_for_correction(self):
        draft = draft_from_layout(LAYOUT.replace("2.000 Nos. 0000119441", "2.000 Nos."))
        self.assertEqual(len(draft["rows"]), 2)
        self.assertEqual(draft["rows"][1]["qty"], "2")
        self.assertEqual(draft["rows"][1]["jobcard_no"], "")
        self.assertTrue(draft["warnings"])

    def test_non_forging_keeps_grade_and_requires_explicit_per_piece_weight(self):
        draft = draft_from_layout(LAYOUT.replace("Forging,Forging", "Heat Treatment")
                                  .replace("Heat Treatment Weight: kg/pic", "Heat Treatment Weight: 59 kg")
                                  .replace("HRC: 62\u00b12", "Hardness: 55\u201360 HRC"))
        row = draft["rows"][0]
        self.assertEqual(row["material"], "EN 20MnCr5")
        self.assertEqual(row["material_source"], "EN 20mncr5 200 X 128mm")
        self.assertEqual(row["weight_per_pc"], "")
        self.assertEqual(row["hrc"], "55\u201360")
        unrelated = draft_from_layout(LAYOUT.replace("HRC: 62\u00b12", "Hardness: 160 HB"))
        self.assertEqual(unrelated["rows"][0]["hrc"], "")

    def test_partial_draft_preserves_manual_values_and_ignores_submitted_total(self):
        draft = draft_from_layout()
        draft["header"]["date"] = ""
        draft["rows"][0].update(jobcard_no="", qty="", material="NULL", part="undefined", total_weight="300")
        draft["rows"][1]["weight_per_pc"] = "Missing"
        header, rows = report_data(draft)
        self.assertEqual(header["date"], "")
        self.assertEqual(rows[0], ["", "NHB 140 \u2014 240 \u00d7 310 \u00d7 80", "", "",
                                   "OD 323 X ID 227 X 90 TL", "62\u00b12", "", Decimal("31.9"), None, ""])
        self.assertEqual(rows[1][6:9], [Decimal(2), "", None])
        draft["rows"][0].update(material="Manual spec", weight_per_pc="0.000123")
        _, rows = report_data(draft)
        self.assertEqual(rows[0][3], "Manual spec")
        self.assertEqual(rows[0][7], Decimal("0.000123"))

    def test_enrichment_requires_exact_jobcard_and_preserves_pdf_values(self):
        draft = draft_from_layout()
        draft["rows"][0].update(forging_size="", model_size="", model_name="", component_size="", weight_per_pc="")
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.__iter__.return_value = [
            dict(job_card_no="0000118635", child_code="NAORC0000022", item_name="Outer Race of NHB 140",
                 card_material="Different material", card_size="", remarks="Do not use this as a model",
                 item_description="Outer Race of NHB 140", item_material="",
                 item_size="Size: 240x310x80\nForging Size: OD 323 X ID 227 X 90 TL\nForging Weight: 31.9 kg/pic"),
            dict(job_card_no="119441", child_code="NAORC0000022", item_name="", card_material="EN9",
                 card_size="", remarks="", item_description="", item_material="", item_size=""),
        ]
        enrich_jobcards(connection, [draft])
        connection.start_transaction.assert_called_once_with(readonly=True)
        cursor.execute.assert_called_once()
        self.assertEqual(cursor.execute.call_args.args[1], ("0000118635", "0000119441"))
        self.assertEqual(draft["jobcard_matches"], 1)
        self.assertEqual(draft["rows"][0]["material"], "EN 20mncr5 200 X 128mm")
        self.assertEqual(draft["rows"][0]["material_source"], "EN 20mncr5 200 X 128mm")
        self.assertEqual(draft["rows"][0]["model_size"], "NHB 140 \u2014 240 \u00d7 310 \u00d7 80")
        self.assertEqual(draft["rows"][0]["forging_size"], "OD 323 X ID 227 X 90 TL")
        self.assertEqual(draft["rows"][0]["weight_per_pc"], "31.9")
        self.assertEqual(draft["rows"][1]["material"], "")

    def test_permission_and_upload_file_validation(self):
        self.assertEqual(self.client.post("/ppc/job-work/extract").status_code, 401)
        self.login("operator")
        self.assertEqual(self.client.post("/ppc/job-work/extract").status_code, 403)
        self.login()
        self.assertEqual(self.client.post("/ppc/job-work/extract",
                                         environ_overrides={"REMOTE_ADDR": "192.0.2.3"}).status_code, 404)
        response = self.client.post("/ppc/job-work/extract", data={
            "files": [(BytesIO(b"not a PDF"), "bad.pdf"),
                      (BytesIO(b"%PDF-"), "bad.xlsx"),
                      (BytesIO(b"%PDF-" + bytes(10 * 1024 * 1024)), "large.pdf")],
        })
        self.assertEqual(response.status_code, 200)
        errors = [result["error"] for result in response.json["results"]]
        self.assertIn("signature", errors[0])
        self.assertIn("Select a PDF", errors[1])
        self.assertIn("10 MiB", errors[2])

    @patch("routes.jobwork_challan.DB_CONFIG", {"host": "127.0.0.1", "database": "jms_demo2"})
    @patch("routes.jobwork_challan.get_connection")
    def test_gst_lookup_upsert_and_missing_migration(self, connect):
        self.login()
        conn = connect.return_value.__enter__.return_value
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = ("24ABCDE1234F1Z5",)
        response = self.client.get("/ppc/job-work/party-gst?party_name=Example+Forge")
        self.assertEqual(response.json["gstin"], "24ABCDE1234F1Z5")
        self.assertEqual(cursor.execute.call_args.args[1], ("example forge",))
        invalid = self.client.put("/ppc/job-work/party-gst", json={"party_name": "Example Forge", "gstin": "123"})
        self.assertEqual(invalid.status_code, 400)
        response = self.client.put("/ppc/job-work/party-gst", json={
            "party_name": " Example   Forge ", "gstin": "24abcde1234f1z5",
        })
        self.assertEqual(response.json["gstin"], "24ABCDE1234F1Z5")
        sql, params = cursor.execute.call_args.args
        self.assertIn("ON DUPLICATE KEY UPDATE", sql)
        self.assertEqual(params, ("example forge", "Example Forge", "24ABCDE1234F1Z5",
                                  "Example Forge", "24ABCDE1234F1Z5"))
        conn.commit.assert_called_once()
        cursor.execute.side_effect = Error(errno=1146)
        self.assertEqual(self.client.get("/ppc/job-work/party-gst?party_name=Example+Forge").status_code, 503)

    @patch("routes.jobwork_challan.DB_CONFIG", {"host": "192.0.2.3", "database": "jms_demo2"})
    @patch("routes.jobwork_challan.get_connection")
    def test_gst_never_connects_to_remote_database(self, connect):
        self.login()
        self.assertEqual(self.client.get("/ppc/job-work/party-gst?party_name=Example+Forge").status_code, 503)
        connect.assert_not_called()

    def test_excel_preserves_text_ids_and_neutralizes_formulas(self):
        self.login()
        draft = draft_from_layout()
        draft["rows"][0]["mtc_no"] = "000001"
        draft["rows"][1]["mtc_no"] = "=2+2"
        response = self.client.post("/ppc/job-work/excel", json=draft)
        self.assertEqual(response.status_code, 200)
        sheet = load_workbook(BytesIO(response.data)).active
        self.assertEqual([cell.value for cell in sheet[8]], [label for _, label, _ in HEADERS])
        self.assertEqual(sheet["B4"].value, "0000027279")
        self.assertEqual(sheet["J9"].value, "0000118635")
        self.assertEqual(sheet["A9"].value, "000001")
        self.assertEqual((sheet["A10"].data_type, sheet["A10"].value), ("s", "=2+2"))
        self.assertEqual(sheet["F9"].value, "62\u00b12")
        self.assertEqual(sheet["G9"].value, 20)
        self.assertAlmostEqual(sheet["H9"].value, 31.9)
        self.assertEqual(sheet["I9"].data_type, "f")
        self.assertIn("ROUND(G9*H9,9)", sheet["I9"].value)
        self.assertIn("COUNT(G10:H10)=2", sheet["I10"].value)
        self.assertIn("SUM(G9:G10)", sheet["G11"].value)
        self.assertIn("Known-weight subtotal", sheet["A12"].value)
        self.assertIn("SUM(I9:I10)", sheet["I12"].value)
        self.assertEqual(sheet.auto_filter.ref, "A8:J10")

    def test_excel_appends_multiline_remark_as_text_below_totals(self):
        self.login()
        draft = draft_from_layout()
        draft["remark"] = "=2+2\nInspect after forging."
        response = self.client.post("/ppc/job-work/excel", json=draft)
        self.assertEqual(response.status_code, 200)
        sheet = load_workbook(BytesIO(response.data)).active
        self.assertEqual(sheet["A13"].value, "Remark:")
        self.assertEqual((sheet["B13"].data_type, sheet["B13"].value), ("s", draft["remark"]))
        self.assertTrue(sheet["B13"].alignment.wrap_text)
        self.assertGreater(sheet.row_dimensions[13].height, 18)
        self.assertEqual(sheet.auto_filter.ref, "A8:J10")
        self.assertIn("SUM(I9:I10)", sheet["I12"].value)
        draft["remark"] = " \n "
        response = self.client.post("/ppc/job-work/excel", json=draft)
        self.assertEqual(load_workbook(BytesIO(response.data)).active.max_row, 12)

    def test_excel_omits_forging_columns_and_keeps_weight_formula_references(self):
        self.login()
        draft = draft_from_layout()
        draft["header"]["processing_type"] = " Heat Treatment "
        draft["rows"][0]["weight_per_pc"] = "31.9"
        response = self.client.post("/ppc/job-work/excel", json=draft)
        self.assertEqual(response.status_code, 200)
        sheet = load_workbook(BytesIO(response.data)).active
        self.assertEqual([cell.value for cell in sheet[8]], [
            "NMTG MTC No.", "Model Size", "Part", "Material", "Qty",
            "Weight / Pc (kg)", "Total Weight (kg)", "Jobcard No.",
        ])
        self.assertEqual(sheet["H9"].value, "0000118635")
        self.assertIn("ROUND(E9*F9,9)", sheet["G9"].value)
        self.assertIn("SUM(E9:E10)", sheet["E11"].value)
        self.assertIn("SUM(G9:G10)", sheet["G12"].value)
        self.assertEqual(sheet.auto_filter.ref, "A8:H10")


if __name__ == "__main__":
    unittest.main()


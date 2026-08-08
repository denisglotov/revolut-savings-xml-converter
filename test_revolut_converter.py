#!/usr/bin/env python3
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from decimal import Decimal
from revolut_converter import (
    clean_amount,
    convert_file,
    detect_csv_type,
    parse_date,
    parse_flexible_cash_csv,
    parse_savings_csv,
)

SAMPLE_SAVINGS_CSV = (
    "Date (UTC),Savings account name,Savings account currency,Description,"
    "Interest rate,Money out,Money in,Balance\n"
    "1 Jul 2026,Savings,EUR,Interest paid,1%,,€0.47,€1000.47\n"
    "2 Jul 2026,Savings,EUR,Main EUR -> Savings EUR,,,€100.00,€1100.47\n"
    "3 Jul 2026,Savings,EUR,Savings EUR -> Main EUR,,€50.00,,€1050.47\n"
)

SAMPLE_FLEXIBLE_CSV = """Date (UTC),Description,Value,Price per share,Quantity of shares
"Jul 1, 2026",Interest PAID USD Class R IE000ZEZXAJ7,$1.50,,
"Jul 1, 2026",Service Fee Charged USD Class IE000ZEZXAJ7,-$0.50,,
"Jul 2, 2026",BUY USD Class R IE000ZEZXAJ7,$200.00,$1,200
"Jul 3, 2026",SELL USD Class R IE000ZEZXAJ7,-$50.00,$1,50
"""

SAMPLE_TEMPLATE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">
  <BkToCstmrStmt>
    <Stmt>
      <Acct>
        <Id><IBAN>LT001234567890123456</IBAN></Id>
        <Ccy>EUR</Ccy>
        <Nm>Main</Nm>
        <Ownr>
          <Nm>Test Company</Nm>
          <PstlAdr><Ctry>LV</Ctry></PstlAdr>
        </Ownr>
        <Svcr><FinInstnId><Nm>Revolut Bank UAB</Nm></FinInstnId></Svcr>
      </Acct>
    </Stmt>
  </BkToCstmrStmt>
</Document>
"""


class TestRevolutConverter(unittest.TestCase):

    def setUp(self):
        self.test_dir = tempfile.TemporaryDirectory()

        self.savings_csv_path = os.path.join(self.test_dir.name, "savings_sample.csv")
        with open(self.savings_csv_path, "w", encoding="utf-8") as f:
            f.write(SAMPLE_SAVINGS_CSV)

        self.flexible_csv_path = os.path.join(self.test_dir.name, "flexible_sample.csv")
        with open(self.flexible_csv_path, "w", encoding="utf-8") as f:
            f.write(SAMPLE_FLEXIBLE_CSV)

        self.template_xml_path = os.path.join(self.test_dir.name, "template_sample.xml")
        with open(self.template_xml_path, "w", encoding="utf-8") as f:
            f.write(SAMPLE_TEMPLATE_XML)

    def tearDown(self):
        self.test_dir.cleanup()

    def test_clean_amount(self):
        self.assertEqual(clean_amount("€16,917.22"), Decimal("16917.22"))
        self.assertEqual(clean_amount("-$400"), Decimal("-400"))
        self.assertEqual(clean_amount("€0.47"), Decimal("0.47"))
        self.assertEqual(clean_amount(""), Decimal("0.00"))

    def test_parse_date(self):
        d1 = parse_date("1 Jul 2026")
        self.assertEqual((d1.year, d1.month, d1.day), (2026, 7, 1))

        d2 = parse_date('"Jul 31, 2026"')
        self.assertEqual((d2.year, d2.month, d2.day), (2026, 7, 31))

    def test_detect_csv_type(self):
        self.assertEqual(detect_csv_type(self.savings_csv_path), "SAVINGS")
        self.assertEqual(detect_csv_type(self.flexible_csv_path), "FLEXIBLE_CASH")

    def test_parse_savings(self):
        data = parse_savings_csv(self.savings_csv_path)
        self.assertEqual(data["statement_type"], "SAVINGS")
        self.assertEqual(data["account_name"], "Savings")
        self.assertEqual(data["currency"], "EUR")
        self.assertEqual(len(data["entries"]), 3)

        # Opening balance check: 1000.47 - 0.47 = 1000.00
        self.assertEqual(data["opening_balance"], Decimal("1000.00"))
        # Closing balance check: 1050.47
        self.assertEqual(data["closing_balance"], Decimal("1050.47"))

    def test_parse_flexible_cash(self):
        data = parse_flexible_cash_csv(self.flexible_csv_path, initial_opening_balance=Decimal("500.00"))
        self.assertEqual(data["statement_type"], "FLEXIBLE_CASH")
        self.assertEqual(data["currency"], "USD")
        self.assertEqual(len(data["entries"]), 4)
        self.assertEqual(data["opening_balance"], Decimal("500.00"))
        # Net change: +1.50 - 0.50 + 200.00 - 50.00 = +151.00 -> Closing = 651.00
        self.assertEqual(data["closing_balance"], Decimal("651.00"))

    def test_convert_savings_xml(self):
        out_xml = os.path.join(self.test_dir.name, "savings_out.xml")
        convert_file(self.savings_csv_path, output_xml=out_xml, template_xml=self.template_xml_path)
        self.assertTrue(os.path.exists(out_xml))

        tree = ET.parse(out_xml)
        root = tree.getroot()
        ns = {'camt': 'urn:iso:std:iso:20022:tech:xsd:camt.053.001.02'}

        # Verify Document tag
        self.assertIn("camt.053.001.02", root.tag)

        # Verify Currency & Account Name
        ccy = root.find('.//camt:Ccy', ns)
        self.assertEqual(ccy.text, "EUR")

        # Verify Balances OPBD & CLBD
        bals = root.findall('.//camt:Bal', ns)
        self.assertEqual(len(bals), 2)
        opbd_amt = bals[0].find('camt:Amt', ns).text
        clbd_amt = bals[1].find('camt:Amt', ns).text
        self.assertEqual(opbd_amt, "1000.00")
        self.assertEqual(clbd_amt, "1050.47")

        # Verify IBAN from template
        iban = root.find('.//camt:IBAN', ns)
        self.assertEqual(iban.text, "LT001234567890123456")

        # Verify Number of Entries
        entries = root.findall('.//camt:Ntry', ns)
        self.assertEqual(len(entries), 3)

    def test_convert_flexible_cash_xml(self):
        out_xml = os.path.join(self.test_dir.name, "flexible_out.xml")
        convert_file(
            self.flexible_csv_path,
            output_xml=out_xml,
            template_xml=self.template_xml_path,
            opening_balance=500.00
        )
        self.assertTrue(os.path.exists(out_xml))

        tree = ET.parse(out_xml)
        root = tree.getroot()
        ns = {'camt': 'urn:iso:std:iso:20022:tech:xsd:camt.053.001.02'}

        # Verify Currency
        ccy = root.find('.//camt:Ccy', ns)
        self.assertEqual(ccy.text, "USD")

        # Verify Balances
        bals = root.findall('.//camt:Bal', ns)
        self.assertEqual(len(bals), 2)
        opbd_amt = bals[0].find('camt:Amt', ns).text
        clbd_amt = bals[1].find('camt:Amt', ns).text
        self.assertEqual(opbd_amt, "500.00")
        self.assertEqual(clbd_amt, "651.00")

        # Verify Entries
        entries = root.findall('.//camt:Ntry', ns)
        self.assertEqual(len(entries), 4)


if __name__ == "__main__":
    unittest.main()

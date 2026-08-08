#!/usr/bin/env python3
"""
Revolut Business CSV to XML camt.053 (V02) Converter

Converts Revolut Business Savings and Flexible Cash Funds CSV monthly statements
into ISO 20022 camt.053.001.02 XML statements matching Revolut's native current account XML exports.
"""

import argparse
import csv
import datetime
import hashlib
import os
import re
import sys
import uuid
import xml.etree.ElementTree as ET
from decimal import Decimal, ROUND_HALF_UP
from xml.dom import minidom


MONTHS_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

CURRENCY_SYMBOLS = {
    "€": "EUR",
    "$": "USD",
    "£": "GBP",
    "zł": "PLN",
    "CHF": "CHF",
}


def clean_amount(val_str: str) -> Decimal:
    """Strips currency symbols, spaces, commas, and parses to Decimal."""
    if not val_str or not val_str.strip():
        return Decimal("0.00")

    s = val_str.strip()
    # Handle negative sign
    is_negative = False
    if s.startswith("-"):
        is_negative = True
        s = s[1:].strip()
    elif s.endswith("-"):
        is_negative = True
        s = s[:-1].strip()

    # Remove currency symbols and non-numeric chars except dot and comma
    s = re.sub(r'[^\d.,]', '', s)
    if not s:
        return Decimal("0.00")

    # Handle thousand separators vs decimal separator
    if "," in s and "." in s:
        # e.g. "1,234.56" -> comma is thousand separator
        s = s.replace(",", "")
    elif "," in s and "." not in s:
        # e.g. "1234,56" or "1,234"
        parts = s.split(",")
        if len(parts[-1]) == 2:
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")

    val = Decimal(s)
    return -val if is_negative else val


def parse_date(date_str: str) -> datetime.date:
    """Parses date string in formats like '1 Jul 2026', 'Jul 1, 2026', '2026-07-01'."""
    s = date_str.strip().strip('"').strip("'")

    # Check YYYY-MM-DD
    m_iso = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})$', s)
    if m_iso:
        return datetime.date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))

    # Check "1 Jul 2026" or "01 Jul 2026"
    m_day_mon = re.match(r'^(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})$', s)
    if m_day_mon:
        day = int(m_day_mon.group(1))
        mon_str = m_day_mon.group(2).lower()
        year = int(m_day_mon.group(3))
        month = MONTHS_MAP.get(mon_str)
        if month:
            return datetime.date(year, month, day)

    # Check "Jul 1, 2026" or "Jul 01, 2026"
    m_mon_day = re.match(r'^([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})$', s)
    if m_mon_day:
        mon_str = m_mon_day.group(1).lower()
        day = int(m_mon_day.group(2))
        year = int(m_mon_day.group(3))
        month = MONTHS_MAP.get(mon_str)
        if month:
            return datetime.date(year, month, day)

    raise ValueError(f"Unable to parse date string: '{date_str}'")


def detect_csv_type(filepath: str) -> str:
    """Detects whether CSV is 'SAVINGS' or 'FLEXIBLE_CASH'."""
    with open(filepath, 'r', encoding='utf-8-sig') as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if not header:
            raise ValueError("CSV file is empty")

        header_str = ",".join(header).lower()
        if "savings account name" in header_str or "savings account currency" in header_str:
            return "SAVINGS"
        elif "price per share" in header_str or "quantity of shares" in header_str:
            return "FLEXIBLE_CASH"
        else:
            if "balance" in header_str and "money in" in header_str:
                return "SAVINGS"
            elif "value" in header_str and ("sell" in header_str or "buy" in header_str or "share" in header_str):
                return "FLEXIBLE_CASH"

    raise ValueError("Could not auto-detect Revolut statement type from CSV headers.")


def parse_savings_csv(filepath: str) -> dict:
    """
    Parses Revolut Savings CSV statement.
    Expected Header: Date (UTC), Savings account name, Savings account currency,
                     Description, Interest rate, Money out, Money in, Balance
    """
    entries = []
    account_name = "Savings"
    currency = "EUR"

    with open(filepath, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    if not rows:
        raise ValueError(f"No transaction rows found in {filepath}")

    for row in rows:
        date_str = row.get("Date (UTC)") or row.get("Date")
        if not date_str:
            continue
        dt = parse_date(date_str)

        acct_name_val = row.get("Savings account name")
        if acct_name_val and acct_name_val.strip():
            account_name = acct_name_val.strip()

        ccy_val = row.get("Savings account currency")
        if ccy_val and ccy_val.strip():
            currency = ccy_val.strip()

        desc = (row.get("Description") or "").strip()
        interest_rate = (row.get("Interest rate") or "").strip()
        money_out = clean_amount(row.get("Money out") or "")
        money_in = clean_amount(row.get("Money in") or "")
        balance = clean_amount(row.get("Balance") or "")

        if money_in > 0:
            direction = "CRDT"
            amount = money_in
        elif money_out > 0:
            direction = "DBIT"
            amount = money_out
        else:
            direction = "CRDT"
            amount = Decimal("0.00")

        entries.append({
            "date": dt,
            "description": desc,
            "interest_rate": interest_rate,
            "amount": amount,
            "direction": direction,
            "balance": balance,
            "money_in": money_in,
            "money_out": money_out,
        })

    entries.sort(key=lambda x: x["date"])

    first_entry = entries[0]
    last_entry = entries[-1]

    opening_balance = first_entry["balance"] - first_entry["money_in"] + first_entry["money_out"]
    closing_balance = last_entry["balance"]

    start_date = entries[0]["date"]
    end_date = entries[-1]["date"]

    return {
        "statement_type": "SAVINGS",
        "account_name": account_name,
        "currency": currency,
        "opening_balance": opening_balance,
        "closing_balance": closing_balance,
        "start_date": start_date,
        "end_date": end_date,
        "entries": entries,
    }


def parse_flexible_cash_csv(filepath: str, initial_opening_balance: Decimal = Decimal("0.00")) -> dict:
    """
    Parses Revolut Flexible Cash Funds CSV statement.
    Header: Date (UTC),Description,Value,Price per share,Quantity of shares
    """
    entries = []
    account_name = "Flexible"
    currency = None

    with open(filepath, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    if not rows:
        raise ValueError(f"No transaction rows found in {filepath}")

    for row in rows:
        date_str = row.get("Date (UTC)") or row.get("Date")
        if not date_str:
            continue
        dt = parse_date(date_str)

        desc = (row.get("Description") or "").strip()
        val_raw = (row.get("Value") or "").strip()

        if not currency:
            for sym, ccy in CURRENCY_SYMBOLS.items():
                if sym in val_raw:
                    currency = ccy
                    break
            if not currency and "USD" in desc:
                currency = "USD"
            elif not currency and "EUR" in desc:
                currency = "EUR"
            elif not currency and "GBP" in desc:
                currency = "GBP"

        val_amount = clean_amount(val_raw)

        if val_amount >= 0:
            direction = "CRDT"
            amount = val_amount
        else:
            direction = "DBIT"
            amount = abs(val_amount)

        entries.append({
            "date": dt,
            "description": desc,
            "amount": amount,
            "direction": direction,
            "raw_value": val_amount,
        })

    if not currency:
        currency = "USD"

    entries.sort(key=lambda x: x["date"])

    start_date = entries[0]["date"]
    end_date = entries[-1]["date"]

    total_credits = sum(e["amount"] for e in entries if e["direction"] == "CRDT")
    total_debits = sum(e["amount"] for e in entries if e["direction"] == "DBIT")

    opening_balance = initial_opening_balance
    closing_balance = opening_balance + total_credits - total_debits

    return {
        "statement_type": "FLEXIBLE_CASH",
        "account_name": account_name,
        "currency": currency,
        "opening_balance": opening_balance,
        "closing_balance": closing_balance,
        "start_date": start_date,
        "end_date": end_date,
        "entries": entries,
    }


def extract_template_metadata(template_path: str) -> dict:
    """Extracts account and owner metadata from an existing Revolut camt.053 XML file."""
    if not template_path or not os.path.exists(template_path):
        return {}

    try:
        tree = ET.parse(template_path)
        root = tree.getroot()

        ns = {'camt': 'urn:iso:std:iso:20022:tech:xsd:camt.053.001.02'}

        acct_elem = root.find('.//camt:Acct', ns)
        if acct_elem is None:
            acct_elem = root.find('.//Acct')
        if acct_elem is None:
            return {}

        metadata = {}

        iban = acct_elem.find('.//camt:IBAN', ns)
        if iban is None:
            iban = acct_elem.find('.//IBAN')
        if iban is not None and iban.text:
            metadata['iban'] = iban.text

        ownr_elem = acct_elem.find('./camt:Ownr', ns)
        if ownr_elem is None:
            ownr_elem = acct_elem.find('./Ownr')
        if ownr_elem is not None:
            metadata['owner_elem'] = ownr_elem

        svcr_elem = acct_elem.find('./camt:Svcr', ns)
        if svcr_elem is None:
            svcr_elem = acct_elem.find('./Svcr')
        if svcr_elem is not None:
            metadata['svcr_elem'] = svcr_elem

        return metadata
    except Exception as e:
        print(f"Warning: Failed to parse template XML '{template_path}': {e}", file=sys.stderr)
        return {}


def format_amount(amount: Decimal) -> str:
    """Formats Decimal to 2 decimal places string."""
    return f"{amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def determine_bktxcd(desc: str) -> tuple:
    """
    Returns (DomainCode, FamilyCode, SubFamilyCode) based on transaction description.
    """
    d_upper = desc.upper()
    if "FEE" in d_upper or "SERVICE FEE" in d_upper:
        return ("ACMT", "OPCL", "FEES")
    elif "INTEREST" in d_upper:
        return ("CAMT", "ACCB", "INTR")
    elif "->" in d_upper or "BUY" in d_upper or "SELL" in d_upper:
        return ("CAMT", "ACCB", "NTAV")
    else:
        return ("CAMT", "ACCB", "NTAV")


def generate_camt053_xml(data: dict, template_metadata: dict = None) -> str:
    """
    Generates ISO 20022 camt.053.001.02 XML string matching Revolut Business output.
    """
    if template_metadata is None:
        template_metadata = {}

    entries = data["entries"]
    currency = data["currency"]
    account_name = data["account_name"]
    opening_balance = data["opening_balance"]
    closing_balance = data["closing_balance"]

    start_date = data["start_date"]
    end_date = data["end_date"]

    now = datetime.datetime.now(datetime.timezone.utc)
    cre_dt_tm = now.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    msg_id = uuid.uuid4().hex
    stmt_id = uuid.uuid4().hex
    seq_nb = str(int(now.timestamp() * 1000))

    fr_dt_tm = f"{start_date.strftime('%Y-%m-%d')}T00:00:00Z"
    to_dt_tm = f"{end_date.strftime('%Y-%m-%d')}T23:59:59.999Z"

    total_entries = len(entries)
    credit_entries = [e for e in entries if e["direction"] == "CRDT"]
    debit_entries = [e for e in entries if e["direction"] == "DBIT"]

    sum_credits = sum(e["amount"] for e in credit_entries)
    sum_debits = sum(e["amount"] for e in debit_entries)
    total_sum = sum_credits + sum_debits
    net_amt = sum_credits - sum_debits

    NS = "urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"
    ET.register_namespace('', NS)

    doc = ET.Element(f"{{{NS}}}Document")
    bk_to_cstmr = ET.SubElement(doc, f"{{{NS}}}BkToCstmrStmt")

    grp_hdr = ET.SubElement(bk_to_cstmr, f"{{{NS}}}GrpHdr")
    ET.SubElement(grp_hdr, f"{{{NS}}}MsgId").text = msg_id
    ET.SubElement(grp_hdr, f"{{{NS}}}CreDtTm").text = cre_dt_tm
    ET.SubElement(grp_hdr, f"{{{NS}}}AddtlInf").text = "All dates are in UTC"

    stmt = ET.SubElement(bk_to_cstmr, f"{{{NS}}}Stmt")
    ET.SubElement(stmt, f"{{{NS}}}Id").text = stmt_id
    ET.SubElement(stmt, f"{{{NS}}}ElctrncSeqNb").text = seq_nb
    ET.SubElement(stmt, f"{{{NS}}}CreDtTm").text = cre_dt_tm

    fr_to_dt = ET.SubElement(stmt, f"{{{NS}}}FrToDt")
    ET.SubElement(fr_to_dt, f"{{{NS}}}FrDtTm").text = fr_dt_tm
    ET.SubElement(fr_to_dt, f"{{{NS}}}ToDtTm").text = to_dt_tm

    acct = ET.SubElement(stmt, f"{{{NS}}}Acct")
    acct_id = ET.SubElement(acct, f"{{{NS}}}Id")

    iban_val = template_metadata.get('iban') or 'LT263250003476438667'
    ET.SubElement(acct_id, f"{{{NS}}}IBAN").text = iban_val

    tp = ET.SubElement(acct, f"{{{NS}}}Tp")
    ET.SubElement(tp, f"{{{NS}}}Cd").text = "CACC"
    ET.SubElement(acct, f"{{{NS}}}Ccy").text = currency
    ET.SubElement(acct, f"{{{NS}}}Nm").text = account_name

    if 'owner_elem' in template_metadata:
        ownr_xml = ET.tostring(template_metadata['owner_elem'], encoding='utf-8').decode('utf-8')
        ownr_tree = ET.fromstring(ownr_xml)
        _copy_element(ownr_tree, acct, NS)
    else:
        ownr = ET.SubElement(acct, f"{{{NS}}}Ownr")
        ET.SubElement(ownr, f"{{{NS}}}Nm").text = "SIA DYMKA"
        pstl = ET.SubElement(ownr, f"{{{NS}}}PstlAdr")
        ET.SubElement(pstl, f"{{{NS}}}PstCd").text = "LV-1021"
        ET.SubElement(pstl, f"{{{NS}}}TwnNm").text = "Rīga"
        ET.SubElement(pstl, f"{{{NS}}}CtrySubDvsn").text = "Rīga"
        ET.SubElement(pstl, f"{{{NS}}}Ctry").text = "LV"
        ET.SubElement(pstl, f"{{{NS}}}AdrLine").text = "Kaivas iela 50K-1"
        ET.SubElement(pstl, f"{{{NS}}}AdrLine").text = "80D"
        ownr_id = ET.SubElement(ownr, f"{{{NS}}}Id")
        org_id = ET.SubElement(ownr_id, f"{{{NS}}}OrgId")
        othr = ET.SubElement(org_id, f"{{{NS}}}Othr")
        ET.SubElement(othr, f"{{{NS}}}Id").text = "50203521431"
        schme = ET.SubElement(othr, f"{{{NS}}}SchmeNm")
        ET.SubElement(schme, f"{{{NS}}}Cd").text = "COID"

    if 'svcr_elem' in template_metadata:
        svcr_xml = ET.tostring(template_metadata['svcr_elem'], encoding='utf-8').decode('utf-8')
        svcr_tree = ET.fromstring(svcr_xml)
        _copy_element(svcr_tree, acct, NS)
    else:
        svcr = ET.SubElement(acct, f"{{{NS}}}Svcr")
        fin_instn = ET.SubElement(svcr, f"{{{NS}}}FinInstnId")
        ET.SubElement(fin_instn, f"{{{NS}}}Nm").text = "Revolut Bank UAB"

    bal_op = ET.SubElement(stmt, f"{{{NS}}}Bal")
    tp_op = ET.SubElement(bal_op, f"{{{NS}}}Tp")
    cd_op = ET.SubElement(tp_op, f"{{{NS}}}CdOrPrtry")
    ET.SubElement(cd_op, f"{{{NS}}}Cd").text = "OPBD"
    amt_op = ET.SubElement(bal_op, f"{{{NS}}}Amt", {"Ccy": currency})
    amt_op.text = format_amount(abs(opening_balance))
    ET.SubElement(bal_op, f"{{{NS}}}CdtDbtInd").text = "CRDT" if opening_balance >= 0 else "DBIT"
    dt_op = ET.SubElement(bal_op, f"{{{NS}}}Dt")
    ET.SubElement(dt_op, f"{{{NS}}}DtTm").text = fr_dt_tm

    bal_cl = ET.SubElement(stmt, f"{{{NS}}}Bal")
    tp_cl = ET.SubElement(bal_cl, f"{{{NS}}}Tp")
    cd_cl = ET.SubElement(tp_cl, f"{{{NS}}}CdOrPrtry")
    ET.SubElement(cd_cl, f"{{{NS}}}Cd").text = "CLBD"
    amt_cl = ET.SubElement(bal_cl, f"{{{NS}}}Amt", {"Ccy": currency})
    amt_cl.text = format_amount(abs(closing_balance))
    ET.SubElement(bal_cl, f"{{{NS}}}CdtDbtInd").text = "CRDT" if closing_balance >= 0 else "DBIT"
    dt_cl = ET.SubElement(bal_cl, f"{{{NS}}}Dt")
    ET.SubElement(dt_cl, f"{{{NS}}}DtTm").text = to_dt_tm

    txs_sum = ET.SubElement(stmt, f"{{{NS}}}TxsSummry")

    ttl_ntries = ET.SubElement(txs_sum, f"{{{NS}}}TtlNtries")
    ET.SubElement(ttl_ntries, f"{{{NS}}}NbOfNtries").text = str(total_entries)
    ET.SubElement(ttl_ntries, f"{{{NS}}}Sum").text = format_amount(total_sum)
    ET.SubElement(ttl_ntries, f"{{{NS}}}TtlNetNtryAmt").text = format_amount(abs(net_amt))
    ET.SubElement(ttl_ntries, f"{{{NS}}}CdtDbtInd").text = "CRDT" if net_amt >= 0 else "DBIT"

    ttl_cdt = ET.SubElement(txs_sum, f"{{{NS}}}TtlCdtNtries")
    ET.SubElement(ttl_cdt, f"{{{NS}}}NbOfNtries").text = str(len(credit_entries))
    ET.SubElement(ttl_cdt, f"{{{NS}}}Sum").text = format_amount(sum_credits)

    ttl_dbt = ET.SubElement(txs_sum, f"{{{NS}}}TtlDbtNtries")
    ET.SubElement(ttl_dbt, f"{{{NS}}}NbOfNtries").text = str(len(debit_entries))
    ET.SubElement(ttl_dbt, f"{{{NS}}}Sum").text = format_amount(sum_debits)

    owner_name = "SIA DYMKA"
    if 'owner_elem' in template_metadata:
        nm_node = template_metadata['owner_elem'].find('.//Nm')
        if nm_node is not None and nm_node.text:
            owner_name = nm_node.text

    for idx, entry in enumerate(entries):
        dt_str = entry["date"].strftime("%Y-%m-%d")
        desc = entry["description"]
        amt_str = format_amount(entry["amount"])
        direction = entry["direction"]

        ntry = ET.SubElement(stmt, f"{{{NS}}}Ntry")
        amt_elem = ET.SubElement(ntry, f"{{{NS}}}Amt", {"Ccy": currency})
        amt_elem.text = amt_str
        ET.SubElement(ntry, f"{{{NS}}}CdtDbtInd").text = direction
        ET.SubElement(ntry, f"{{{NS}}}Sts").text = "BOOK"

        bkg_dt = ET.SubElement(ntry, f"{{{NS}}}BookgDt")
        ET.SubElement(bkg_dt, f"{{{NS}}}Dt").text = dt_str

        val_dt = ET.SubElement(ntry, f"{{{NS}}}ValDt")
        ET.SubElement(val_dt, f"{{{NS}}}Dt").text = dt_str

        hash_input = f"{dt_str}_{desc}_{amt_str}_{direction}_{idx}"
        ref_id = hashlib.md5(hash_input.encode('utf-8')).hexdigest()
        ET.SubElement(ntry, f"{{{NS}}}AcctSvcrRef").text = ref_id

        domn_cd, fmly_cd, sub_fmly_cd = determine_bktxcd(desc)
        bk_tx_cd = ET.SubElement(ntry, f"{{{NS}}}BkTxCd")
        domn = ET.SubElement(bk_tx_cd, f"{{{NS}}}Domn")
        ET.SubElement(domn, f"{{{NS}}}Cd").text = domn_cd
        fmly = ET.SubElement(domn, f"{{{NS}}}Fmly")
        ET.SubElement(fmly, f"{{{NS}}}Cd").text = fmly_cd
        ET.SubElement(fmly, f"{{{NS}}}SubFmlyCd").text = sub_fmly_cd

        ntry_dtls = ET.SubElement(ntry, f"{{{NS}}}NtryDtls")
        tx_dtls = ET.SubElement(ntry_dtls, f"{{{NS}}}TxDtls")

        rltd = ET.SubElement(tx_dtls, f"{{{NS}}}RltdPties")
        if owner_name:
            init_pty = ET.SubElement(rltd, f"{{{NS}}}InitgPty")
            ET.SubElement(init_pty, f"{{{NS}}}Nm").text = owner_name

        if direction == "CRDT":
            dbtr = ET.SubElement(rltd, f"{{{NS}}}Dbtr")
            if owner_name:
                ET.SubElement(dbtr, f"{{{NS}}}Nm").text = owner_name
        else:
            cdtr = ET.SubElement(rltd, f"{{{NS}}}Cdtr")
            if owner_name:
                ET.SubElement(cdtr, f"{{{NS}}}Nm").text = owner_name

        rmt_inf = ET.SubElement(tx_dtls, f"{{{NS}}}RmtInf")
        ET.SubElement(rmt_inf, f"{{{NS}}}Ustrd").text = desc
        ET.SubElement(tx_dtls, f"{{{NS}}}AddtlTxInf").text = desc

    raw_xml = ET.tostring(doc, encoding='utf-8')
    dom = minidom.parseString(raw_xml)
    xml_header = '<?xml version="1.0" encoding="UTF-8"?>'
    xml_body = dom.documentElement.toxml()
    return xml_header + xml_body


def _copy_element(src_elem, parent_elem, ns_uri):
    """Helper to copy element tree into parent element under namespace."""
    tag_name = src_elem.tag.split('}')[-1] if '}' in src_elem.tag else src_elem.tag
    new_elem = ET.SubElement(parent_elem, f"{{{ns_uri}}}{tag_name}", src_elem.attrib)
    new_elem.text = src_elem.text
    for child in src_elem:
        _copy_element(child, new_elem, ns_uri)


def convert_file(input_csv: str, output_xml: str = None, template_xml: str = None, opening_balance: float = 0.0) -> str:
    """Converts a single Revolut CSV file into ISO 20022 camt.053 XML."""
    if not os.path.exists(input_csv):
        raise FileNotFoundError(f"Input CSV file not found: {input_csv}")

    csv_type = detect_csv_type(input_csv)

    if csv_type == "SAVINGS":
        data = parse_savings_csv(input_csv)
    else:
        data = parse_flexible_cash_csv(input_csv, initial_opening_balance=Decimal(str(opening_balance)))

    template_metadata = extract_template_metadata(template_xml) if template_xml else {}

    xml_content = generate_camt053_xml(data, template_metadata)

    if not output_xml:
        base_name = os.path.splitext(input_csv)[0]
        output_xml = f"{base_name}.xml"

    with open(output_xml, 'w', encoding='utf-8') as f:
        f.write(xml_content)

    print(f"Successfully converted '{input_csv}' ({csv_type}) -> '{output_xml}'")
    return output_xml


def main():
    parser = argparse.ArgumentParser(
        description="Convert Revolut Savings and Flexible Cash CSV statements to XML camt.053 (V02)."
    )
    parser.add_argument(
        "input",
        help="Path to input CSV file or directory containing CSV statements."
    )
    parser.add_argument(
        "-o", "--output",
        help="Path to output XML file (default: same name as CSV with .xml extension)."
    )
    parser.add_argument(
        "-t", "--template",
        help="Path to reference Revolut camt.053 XML statement to copy owner/account metadata from."
    )
    parser.add_argument(
        "-b", "--opening-balance",
        type=float,
        default=0.0,
        help="Initial opening balance for Flexible Cash statements (default: 0.0)."
    )

    args = parser.parse_args()

    if os.path.isdir(args.input):
        for root, _, files in os.walk(args.input):
            for file in files:
                if file.lower().endswith(".csv"):
                    csv_path = os.path.join(root, file)
                    try:
                        convert_file(
                            csv_path,
                            template_xml=args.template,
                            opening_balance=args.opening_balance
                        )
                    except Exception as e:
                        print(f"Error converting '{csv_path}': {e}", file=sys.stderr)
    else:
        convert_file(
            args.input,
            output_xml=args.output,
            template_xml=args.template,
            opening_balance=args.opening_balance
        )


if __name__ == "__main__":
    main()

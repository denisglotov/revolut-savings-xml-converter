# Revolut Business Savings & Flexible Cash CSV to XML (camt.053) Converter

Convert Revolut Business **Savings** and **Flexible Cash Funds** CSV monthly statements into standard ISO 20022 `camt.053.001.02` XML statements.

Revolut Business natively exports `camt.053` XML statements only for current accounts. This tool generates matching `camt.053` XML statements for Revolut Savings and Flexible Cash Funds accounts so they can be seamlessly imported into accounting and ERP systems (e.g. Odoo, Xero, QuickBooks, SAP, 1C).

---

## Features

- **Auto-Detection**: Automatically detects whether a statement is a **Savings** or **Flexible Cash Funds** account based on CSV headers.
- **Template Metadata Integration**: Reads metadata from an existing Revolut current account statement (`account-statement_*.xml`) to copy company owner details, postal address, company ID (`COID`), IBAN, and bank servicer information (`Revolut Bank UAB`) directly into the output XML.
- **Exact Balance Calculations**:
  - **Savings Accounts**: Computes exact Opening (`OPBD`) and Closing (`CLBD`) balances directly from line-by-line balance data.
  - **Flexible Cash Funds**: Computes credit/debit totals and net changes, supporting custom opening balance configuration.
- **Revolut ISO 20022 Alignment**: Generates Bank Transaction Codes (`BkTxCd`):
  - Interest payments -> `CAMT / ACCB / INTR`
  - Service fees -> `ACMT / OPCL / FEES`
  - Internal transfers (`BUY`, `SELL`, `Main -> Savings`) -> `CAMT / ACCB / NTAV`
- **Zero Third-Party Dependencies**: Written in pure Python 3 using standard library packages (`csv`, `xml.etree.ElementTree`, `datetime`, `decimal`, `argparse`).

---

## Requirements

- Python 3.8+

---

## Quick Start

### Convert a Savings CSV Statement
```bash
python3 revolut_converter.py savings_monthly-statement_01-Jul-2026_31-Jul-2026.csv -t account-statement_01-Jul-2026_31-Jul-2026.xml
```

### Convert a Flexible Cash CSV Statement
```bash
python3 revolut_converter.py flexible-cash-funds_monthly-statement_01-Jul-2026_31-Jul-2026.csv -t account-statement_01-Jul-2026_31-Jul-2026.xml
```

---

## Usage & CLI Options

```text
usage: revolut_converter.py [-h] [-o OUTPUT] [-t TEMPLATE] [-b OPENING_BALANCE] input

Convert Revolut Savings and Flexible Cash CSV statements to XML camt.053 (V02).

positional arguments:
  input                 Path to input CSV file or directory containing CSV statements.

options:
  -h, --help            show this help message and exit
  -o, --output OUTPUT   Path to output XML file (default: same name as CSV with .xml extension).
  -t, --template TEMPLATE
                        Path to reference Revolut camt.053 XML statement to copy owner/account metadata from.
  -b, --opening-balance OPENING_BALANCE
                        Initial opening balance for Flexible Cash statements (default: 0.0).
```

### Batch Processing
Convert all CSV statements in a directory at once:
```bash
python3 revolut_converter.py ./statements/ -t account-statement.xml
```

---

## Running Unit Tests & Linting

### Unit Tests
Run the test suite using Python's standard `unittest` framework:
```bash
python3 -m unittest test_revolut_converter.py
```

### Code Formatting & Linting
Check syntax compilation and linting:
```bash
python3 -m py_compile revolut_converter.py test_revolut_converter.py
flake8 .
```

---

## Continuous Integration

This repository includes a GitHub Actions workflow ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) that automatically triggers on every push and pull request to `main`/`master`.

The CI pipeline runs:
1. Matrix testing across Python versions `3.10`, `3.11`, `3.12`, and `3.13`.
2. Code linting with `flake8` (matching `pylsp`).
3. The unit test suite (`unittest`).
4. End-to-end statement conversion tests for both Savings and Flexible Cash statements.

---

## File Structure

```text
.
├── .github/workflows/ci.yml  # GitHub Actions CI workflow
├── revolut_converter.py       # Core converter CLI & library
├── test_revolut_converter.py  # Unit and integration tests
├── README.md                  # Documentation
└── .gitignore                 # Git ignore rules
```

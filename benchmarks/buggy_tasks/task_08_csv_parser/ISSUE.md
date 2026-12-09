# Issue: Custom CSV parser corrupts quoted fields, escaped quotes, embedded newlines, and empty trailing columns

Data ingestion fails on real exports parsed by `csv_parser.py`:
1. Quoted fields containing commas (e.g., `"Smith, John"`) are split across multiple columns.
2. Escaped double quotes (`""`) inside quoted fields are mangled instead of unescaped to `"`.
3. Embedded newlines inside quoted fields split one record into two broken rows, and CRLF (`\r\n`) endings leave stray `\r` characters.
4. Unterminated quoted fields silently produce malformed rows instead of raising `ValueError`.

Fix `csv_parser.py` (implementing the parser directly without delegating to stdlib `csv`) so all tests in `test_csv_parser.py` pass without modifying the test suite.

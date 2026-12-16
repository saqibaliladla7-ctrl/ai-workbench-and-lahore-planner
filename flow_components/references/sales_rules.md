# Sales CSV and metric rules

Expected CSV columns are ORDERDATE, PRODUCTLINE, SALES, and STATUS. Dates must include a year and month. For the demo metric, group orders by calendar month and sum SALES only for rows whose STATUS is Shipped. Exclude Cancelled orders. Product-line comparison uses the requested months when present, otherwise the latest two months in the file. A decline is previous shipped sales minus current shipped sales; show the signed change as well. This file is fictional and does not define profit: profit requires a cost column.

## Monthly trend

Return every month found in the uploaded export with shipped-sales total. Never include cancelled or other non-shipped rows. Keep chart and table values calculated from the uploaded CSV.

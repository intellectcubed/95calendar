# Calendar testing script
This script will be used to set up test cases and also compare results of calendar testing.  It will primarily be used for the development environment (port 7007) but can be forced to operate on production if necessary.  A parameter --environment [prod|devo] defaults to devo.

This will call on api methods implemented in this project.  The following methods will be added:

## `GET /calendar/copy-month?from_tab=&to_tab=&day=`
### Parameters
- from_tab (tab name of the source spreadsheet).  Example: "Prod September 2026"
- to_tab (tab name of the target spreadsheet).  Example: "September 2026"
- day (optional) - number indicating specific day (eg. 1 or 10).  If not specified, works on the entire month
Copies a day, or the entire month calendar from the from_tab to the to_tab, overwriting the destination.  If month, uses the new `GET /calendar/month/{YYYYMM}` and `POST /calendar/month/{YYYYMM}/apply` apis to apply to entire month

## `GET /calendar/compare-month?from_tab&to_tab&day
Compare the day specified (or entire month if no day specified).  Same parameters as the copy-month api.  Will operate on the entire month using the bulk api.

### Output:
JSON that shows each difference.  Each section will show day, then original and modified.  Only show the deltas

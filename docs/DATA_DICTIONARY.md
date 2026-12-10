# Data dictionary (generated from aic/ingestion/mapping.py)

Every source column is mapped to one of these canonical fields in the Import screen (suggestions are shown; you confirm). Unmapped columns are kept as extra attributes - nothing is discarded. Mappings are remembered per layout (header signature); a changed layout is reported as schema drift.


## Asset management / site allocation (`asset`)

| Field | Type | Meaning | Recognised header examples |
|---|---|---|---|
| `asset_id` | id | Unique internal asset/equipment code | ASSET ID, ASSET CODE, ASSET NO, EQUIPMENT CODE, EQUIPMENT NO, EQPT CODE |
| `serial_no` | id | Manufacturer serial number (scope by make) | SERIAL NO, SERIAL NUMBER, SR NO., SL NO MACHINE, MACHINE SERIAL, PIN |
| `chassis_no` | id | Vehicle chassis number | CHASSIS NO, CHASSIS NUMBER, CHASIS NO, VIN, CHASSIS |
| `engine_no` | id | Engine number (engine may be replaced) | ENGINE NO, ENGINE NUMBER, ENG NO, ENGINE SR NO |
| `registration_no` | id | Vehicle registration number | REGISTRATION NO, REG NO, VEHICLE NO, RTO NO, REGN NO, VEHICLE NUMBER |
| `description` | text | Free-text equipment description | DESCRIPTION, ASSET DESCRIPTION, EQUIPMENT DESCRIPTION, ASSET NAME, EQUIPMENT NAME, PARTICULARS |
| `asset_type` | text | Equipment type label | ASSET TYPE, EQUIPMENT TYPE, TYPE, CATEGORY, EQUIPMENT CATEGORY, MACHINE TYPE |
| `make` | text | Make / brand as recorded | MAKE, BRAND, MANUFACTURER, OEM, MFG, COMPANY |
| `model` | text | Model / variant | MODEL, MODEL NO, MODEL NUMBER, VARIANT |
| `capacity` | text | Capacity / size specification | CAPACITY, SIZE, SPECIFICATION, SPEC, RATING, KVA |
| `department` | text | Owning department | DEPARTMENT, DEPT, DIVISION, OWNING DEPARTMENT, BUSINESS UNIT, VERTICAL |
| `using_department` | text | Using department (if distinct) | USING DEPARTMENT, USER DEPARTMENT, USED BY |
| `sbu` | text | SBU / TB group | SBU, TB GROUP, BRANCH, SBU/TB GROUP |
| `site` | text | Current site/project allocation | SITE, SITE NAME, PROJECT SITE, LOCATION, CURRENT SITE, CURRENT LOCATION |
| `project` | text | Project / contract | PROJECT, PROJECT NAME, CONTRACT, JOB, PROJECT CODE, CUSTOMER |
| `site_status` | text | Site active/inactive status | SITE STATUS, PROJECT STATUS, SITE ACTIVE, ACTIVE/INACTIVE, ACTIVE / NON ACTIVE, SITE STATE |
| `allocation_date` | date | Date allocated to current site | ALLOCATION DATE, DEPLOYMENT DATE, MOBILISATION DATE, MOBILIZATION DATE, DATE OF DEPLOYMENT, TRANSFER DATE |
| `status` | text | Operational / working status | STATUS, ASSET STATUS, WORKING STATUS, CONDITION, MACHINE STATUS, OPERATIONAL STATUS |
| `ownership` | text | Owned / hired / leased | OWNERSHIP, OWN/HIRE, OWNED/HIRED, HIRE/OWN, OWNERSHIP TYPE |
| `vendor` | text | Supplier / rental owner | VENDOR, SUPPLIER, HIRED FROM, OWNER NAME, PARTY, DEALER |
| `acquisition_date` | date | Acquisition / purchase date | PURCHASE DATE, ACQUISITION DATE, DATE OF PURCHASE, CAPITALISATION DATE, PUT TO USE DATE, YEAR OF PURCHASE |
| `acquisition_value` | amount | Acquisition / capitalised cost | PURCHASE VALUE, ACQUISITION COST, COST, PURCHASE COST, GROSS BLOCK, CAPITALISED VALUE |
| `qty` | qty | Quantity on the register row (if group rows) | QTY, QUANTITY, NOS, NO OF UNITS, NUMBERS |
| `snapshot_date` | date | Report / snapshot date of the row | AS ON, AS ON DATE, REPORT DATE, SNAPSHOT DATE, DATE AS ON, UPDATED ON |
| `remarks` | text | Remarks | REMARKS, REMARK, NOTES, COMMENTS |
| `po_no` | id | Purchase order number (if recorded on the register) | PO NO, PO NUMBER, P.O. NO, PURCHASE ORDER NO, PO REF |
| `grn_no` | id | Goods receipt note number | GRN NO, GRN NUMBER, GRN, MRN NO |
| `credit_period` | text | Credit period / payment terms | CREDIT PERIOD, CREDIT DAYS, PAYMENT TERMS |
| `foc` | text | Free of cost indicator | FOC, FREE OF COST, F.O.C |

## PO released (`po`)

| Field | Type | Meaning | Recognised header examples |
|---|---|---|---|
| `po_no` | id | Purchase order number | PO NO, PO NUMBER, P.O. NO, PO, ORDER NO, PURCHASE ORDER |
| `po_line_no` | id | PO line / item serial | LINE NO, PO LINE, ITEM NO, LINE, SR NO, S NO |
| `revision` | id | Amendment / revision | REVISION, AMENDMENT, AMD NO, REV, REV NO, AMENDMENT NO |
| `po_date` | date | PO release/approval date | PO DATE, ORDER DATE, RELEASE DATE, RELEASED DATE, APPROVAL DATE, DATE |
| `po_status` | text | PO status | STATUS, PO STATUS, ORDER STATUS |
| `vendor` | text | Vendor / supplier | VENDOR, SUPPLIER, VENDOR NAME, PARTY, PARTY NAME, SUPPLIER NAME |
| `item_code` | id | Item code | ITEM CODE, MATERIAL CODE, PART NO, ITEM NO., MATERIAL NO, CODE |
| `description` | text | Item description | DESCRIPTION, ITEM DESCRIPTION, ITEM NAME, MATERIAL DESCRIPTION, PARTICULARS, EQUIPMENT |
| `asset_type` | text | Equipment type | ASSET TYPE, EQUIPMENT TYPE, TYPE, CATEGORY |
| `make` | text | Make | MAKE, BRAND, MANUFACTURER, OEM |
| `model` | text | Model | MODEL, MODEL NO |
| `capacity` | text | Capacity | CAPACITY, SIZE, SPECIFICATION |
| `qty` | qty | Ordered quantity | QTY, QUANTITY, ORDER QTY, ORDERED QTY, PO QTY, ORD QTY |
| `cancelled_qty` | qty | Cancelled quantity | CANCELLED QTY, CANCEL QTY, SHORT CLOSED QTY, SHORT CLOSE QTY |
| `uom` | text | Unit of measure | UOM, UNIT, UNITS, U/M |
| `rate` | amount | Unit rate | RATE, UNIT PRICE, PRICE, UNIT RATE, BASIC RATE |
| `amount` | amount | Line amount | AMOUNT, VALUE, LINE VALUE, TOTAL VALUE, BASIC AMOUNT, PO VALUE |
| `currency` | text | Currency | CURRENCY, CURR, CCY |
| `due_date` | date | Agreed delivery / due date | DUE DATE, DELIVERY DATE, SCHEDULE DATE, EXPECTED DATE, PROMISED DATE, REQUIRED BY |
| `site` | text | Delivery site / project | SITE, DELIVERY SITE, PROJECT, LOCATION, SHIP TO, DELIVERY LOCATION |
| `department` | text | Department | DEPARTMENT, DEPT, DIVISION |
| `pi_no` | id | Proforma invoice number | PI NO, PI NUMBER, PROFORMA INVOICE, PROFORMA INVOICE NO, PI REF, PI |
| `pi_date` | date | Proforma invoice received date | PI DATE, PI RECEIVED DATE, PROFORMA DATE, PI RECEIVED |
| `grn_no` | id | Goods receipt note number | GRN NO, GRN NUMBER, GRN, MRN NO, GOODS RECEIPT NO |
| `credit_period` | text | Credit period / payment terms | CREDIT PERIOD, CREDIT DAYS, PAYMENT TERMS, CREDIT, PAYMENT TERM |
| `foc` | text | Free of cost indicator | FOC, FREE OF COST, F.O.C, FOC/PAID, FOC Y/N |
| `remarks` | text | Remarks | REMARKS, REMARK, NOTES, COMMENTS |

## DO issued / dispatched (`do`)

| Field | Type | Meaning | Recognised header examples |
|---|---|---|---|
| `do_no` | id | Delivery/dispatch order number | DO NO, DO NUMBER, D.O. NO, DELIVERY ORDER, DELIVERY ORDER NO, DISPATCH NO |
| `do_line_no` | id | DO line | DO LINE, LINE NO, ITEM NO, LINE, SR NO, SL NO |
| `do_date` | date | DO creation/issue date | DO DATE, ISSUE DATE, DELIVERY ORDER DATE, DATE, CHALLAN DATE, DC DATE |
| `do_type` | text | DO type (purchase/transfer/return) | DO TYPE, TYPE, TRANSACTION TYPE, MOVEMENT TYPE, DOC TYPE |
| `do_status` | text | DO status | STATUS, DO STATUS, DISPATCH STATUS |
| `po_no` | id | Referenced PO number | PO NO, PO NUMBER, PO REF, AGAINST PO, REF PO, PO |
| `po_line_no` | id | Referenced PO line | PO LINE, PO LINE NO, PO ITEM, PO SR NO |
| `item_code` | id | Item code | ITEM CODE, MATERIAL CODE, PART NO, CODE |
| `description` | text | Item description | DESCRIPTION, ITEM DESCRIPTION, ITEM NAME, PARTICULARS, EQUIPMENT, ITEM |
| `make` | text | Make | MAKE, BRAND |
| `model` | text | Model | MODEL |
| `qty_issued` | qty | DO issued quantity | DO QTY, ISSUED QTY, ISSUE QTY, QTY, QUANTITY, DELIVERY QTY |
| `qty_dispatched` | qty | Confirmed dispatched quantity | DISPATCHED QTY, DISPATCH QTY, SHIPPED QTY, DESPATCHED QTY |
| `qty_received` | qty | Verified received quantity | RECEIVED QTY, RECEIPT QTY, GRN QTY, ACCEPTED QTY, RECD QTY |
| `uom` | text | Unit of measure | UOM, UNIT, UNITS |
| `dispatch_date` | date | Actual dispatch date | DISPATCH DATE, DESPATCH DATE, SHIPPED DATE, GATE OUT DATE |
| `receipt_date` | date | Verified receipt date | RECEIPT DATE, GRN DATE, RECEIVED DATE, ARRIVAL DATE, MRN DATE |
| `from_site` | text | Origin | FROM, FROM SITE, ORIGIN, SOURCE, DISPATCH FROM, FROM LOCATION |
| `to_site` | text | Destination site | TO, TO SITE, DESTINATION, DELIVERY SITE, SITE, DISPATCH TO |
| `vendor` | text | Vendor / transporter | VENDOR, SUPPLIER, PARTY, TRANSPORTER |
| `asset_id` | id | Asset code if serialised | ASSET ID, ASSET CODE, EQUIPMENT CODE, MACHINE NO |
| `serial_no` | id | Serial | SERIAL NO, SERIAL NUMBER, CHASSIS NO |
| `grn_no` | id | Goods receipt note number | GRN NO, GRN NUMBER, GRN, MRN NO |
| `credit_period` | text | Credit period / payment terms | CREDIT PERIOD, CREDIT DAYS, PAYMENT TERMS |
| `foc` | text | Free of cost indicator | FOC, FREE OF COST, F.O.C |
| `remarks` | text | Remarks | REMARKS, REMARK, NOTES, COMMENTS |

## Site / project master (optional) (`site_master`)

| Field | Type | Meaning | Recognised header examples |
|---|---|---|---|
| `site` | text | Site / project name | SITE, SITE NAME, PROJECT, PROJECT NAME, LOCATION |
| `site_status` | text | Active/inactive/closed | STATUS, SITE STATUS, PROJECT STATUS, ACTIVE/INACTIVE |
| `status_date` | date | Status effective date | STATUS DATE, CLOSED DATE, CLOSURE DATE, COMPLETION DATE, AS ON |
| `project` | text | Project / customer | CUSTOMER, CLIENT, PROJECT CODE |


## Operational asset record (`op_asset`, maintained in the app)

| Field | Meaning |
|---|---|
| `asset_id` | Permanent internal ID (`AIC-000001`), never derived from the PO number |
| `origin` | `manual` (Add form), `register` (asset master import), `po` (PO / planning line), `do` (DO line without PO link) |
| `po_no` / `po_state` | PO number, or a missing-information state: `pending`, `not_assigned`, `not_applicable`, `missing` |
| `grn_no` / `grn_state` | Same for GRN |
| `type/make/model/vendor _raw` | Exactly as typed or imported |
| `type/make/model/vendor _std` | Standardised value (local knowledge base); `_choice` records whether the user kept the original |
| `credit_raw`, `credit_days`, `credit_state` | Credit period as entered; days only when unambiguous (`days`, `advance`, `immediate`, `months_converted`, `multiple`, `unclassified`) |
| `foc_raw`, `foc_class` | FOC as entered; class `foc`, `paid`, `partial`, `foc_mentioned`, placeholder, `unclassified` (meaning pending business confirmation) |
| `proc_stage` | -1 pre-existing (not tracked), 0 PO Initiated, 1 PO Done, 2 PI Received, 3 DO Done (displayed "DO Received", final) |
| `log_stage`, `log_cycle` | none / dispatched / in_transit / located; cycle increments for each later movement |
| `op_status` | not_assessed / active / inactive / idle / maintenance - independent of site status |
| `intended_site`, `confirmed_site`, `previous_site`, `site_state` | Destination, confirmed current site, previous site; state none / intended / awaiting_verification / confirmed |
| `manual_fields` | Fields a person set; imports never overwrite them silently (conflict raised instead) |
| `op_event` | Full history: category, event, previous, new, recorded time, effective time, source, reference, note, reverted flag |

"""Stage 5 - the monthly Excel report, output/Monthly_Monitoring_YYYY-MM.xlsx.

Actual, expected and reserve components are written as values. Everything that follows from
them (A/E, Garwood interval, flag, credibility, totals, reconciliation) is a live Excel
formula, so a reader can click a cell and trace it. Each formula is stored with the result
calculated in Python, so the numbers also show in Protected View and in previews.
"""
import math
from datetime import datetime

import numpy as np
import pandas as pd
import xlsxwriter
from xlsxwriter.utility import xl_rowcol_to_cell as cell

from checks import inforce_movement, minus_signs
from generate_data import DAY, ROOT, month_bounds
from reserves import MOVEMENT

PRODUCTS = ["Term Life", "Whole Life", "Endowment"]
CHANNELS = ["Agency", "Bancassurance", "Digital"]
ALL = "All"
INK, MUTED, RULE, HEAD = "#191919", "#666666", "#C2C2C2", "#0F4A96"
BLUE, LIGHT_BLUE, RED = "#257DE0", "#84B9F3", "#DC3C3D"
STATUS_COLOURS = {                       # fill, text; the word is always shown as well
    "Red": ("#F9D5D5", "#8F1A1B"), "FAIL": ("#F9D5D5", "#8F1A1B"),
    "Green": ("#D3F0D8", "#006C10"), "PASS": ("#D3F0D8", "#006C10"),
    "Grey": ("#E7E7E7", "#555555"), "WARN": ("#FDEBC4", "#6B4700"),
}
# Header alignment follows the column: text left, words that are centred below centred, numbers right
TEXT_COLUMNS = {"", "Product", "Channel", "Policy year", "Study", "Segment", "Code", "Check", "Detail",
                "Example policy_ids", "Parameter", "Note", "Applies to", "Error", "Found by", "Topic", "Description"}
CENTRED_COLUMNS = {"Flag", "Flag YTD", "Status", "Month"}
COUNT, DECIMAL, PERCENT, RATIO = "#,##0", "#,##0.0", "0.0%", "0.00"
MILLION, BILLION = "#,##0.0,,", "#,##0.0,,,;(#,##0.0,,,);0.0"

# Which check finds each of the data errors in config.yaml
FOUND_BY = {"duplicate_policy": "C01", "negative_issue_age": "C02", "age_over_100": "C02",
            "event_before_issue": "C03", "missing_sum_assured": "C04"}

METHODOLOGY = [
    ("Data", "All policies and events are synthetic, generated with a fixed random seed. No real policyholder "
             "or company data is used. Deviations and data errors were inserted on purpose and are listed with "
             "the assumptions, so the reader can check that the pipeline finds them."),
    ("Data checks", "C01–C05 look at all data received up to the reporting month and exclude what cannot be used. "
                    "C06 and C07 reconcile the in-force and the claims of the reporting month. A policy whose event "
                    "is dated before its issue date stays in force until the date is corrected."),
    ("Exposure", "Central exposure in policy-years: days active in the month / 365. Deaths and lapses count up to and "
                 "including the event date, maturities up to the day before. Age (last birthday) and policy year are "
                 "read at the first active day of each month."),
    ("Expected events", "Deaths: sum of exposure × μ, with μ = −ln(1 − q). Lapses: sum of exposure × ν, with "
                        "ν = −ln(1 − w). This assumes a constant force of decrement within the year. Amounts are "
                        "weighted by sum assured."),
    ("Confidence interval", "Exact 95% Poisson (Garwood) interval for A/E by count: χ²(2.5%; 2A) / 2E to "
                            "χ²(97.5%; 2A + 2) / 2E. There is no interval for A/E by amount, because claim sizes "
                            "vary too and a Poisson interval would be too narrow."),
    ("Flags", "Red: the whole interval is above 100%. Green: the whole interval is below 100%. Grey: too few expected "
              "events to conclude. Normal: the interval includes 100%."),
    ("False alarms", "About 30 cells are tested at the 95% level, so one or two flags by chance are normal. A red cell "
                     "is treated as a finding only if it is red year to date and was red in at least two consecutive "
                     "months."),
    ("Commentary", "Written by fixed rules, not by AI. Among the products and channels that qualify as a finding, the one "
                   "furthest from 100% is reported first. Its policies are then set aside and the rest is tested again, "
                   "so a segment that is red only because of another one is not reported. Findings are listed by the "
                   "difference between actual and expected amount."),
    ("Mix effects", "A total, or a cell that cuts across segments, can be red because of one segment inside it. Read "
                    "mortality by product and lapse by channel before drawing a conclusion from a total."),
    ("Mortality by month", "Mortality by product × channel has fewer than 5 expected deaths a month, so it is shown year "
                           "to date. Monthly mortality is shown for the whole portfolio only."),
    ("Credibility", "Limited fluctuation credibility: full credibility at n0 = (z / k)² claims, Z = min(1, √(A / n0)). "
                    "Credible A/E = Z × A/E + (1 − Z) × 100%."),
    ("Reserves", "Net premium reserve per policy: death benefits at the end of the policy year, level yearly net "
                 "premiums for the whole term. Endowment pays at maturity, Whole Life at age 100. Between anniversaries "
                 "V(t + s) = (1 − s) × (V(t) + P) + s × V(t + 1), which includes the unearned net premium."),
    ("Limitations", "The reserve is not a PSAK 117 liability: no BEL, risk adjustment or CSM, no expenses and no lapse "
                    "assumption. A lapse only releases the reserve, whereas in practice a surrender value would usually "
                    "be paid. Morbidity, unit-linked business and reinsurance are out of scope."),
]


class Report:
    """Holds the workbook, its formats and the results, so each sheet is one short method."""

    def __init__(self, path, month, cfg, assume, policies, events, checks, ae, reserves, commentary):
        self.month, self.cfg, self.assume = month, cfg, assume
        self.policies, self.events, self.checks = policies, events, checks
        self.reserves, self.commentary = reserves, commentary
        self.results = {tuple(r[:7]): r for r in ae.itertuples(index=False)}
        self.months = sorted(ae["month"].unique())
        self.month_name = pd.Timestamp(month).strftime("%B %Y")
        self.book = xlsxwriter.Workbook(path, {"use_future_functions": True, "nan_inf_to_errors": False})
        # A fixed creation date keeps the file identical when nothing has changed
        self.book.set_properties({"title": f"Monthly monitoring {month} (synthetic data)",
                                  "created": datetime.combine(pd.Timestamp(month).date(), datetime.min.time())})
        self.formats = {}
        names = ["Summary", "AE_Mortality", "AE_Lapse", "Trend", "Reserve_Movement", "Data_Checks",
                 "Assumptions", "Methodology"]
        self.sheets = {n: self.book.add_worksheet(n) for n in names}

    # ---------- small helpers ----------

    def fmt(self, num=None, **props):
        key = (num, tuple(sorted(props.items())))
        if key not in self.formats:
            base = {"font_name": "Arial", "font_size": 10, "font_color": INK, "valign": "vcenter"}
            if num:
                base["num_format"] = num
            self.formats[key] = self.book.add_format({**base, **props})
        return self.formats[key]

    def head(self, sheet, title, note=None):
        ws = self.sheets[sheet]
        ws.hide_gridlines(2)
        ws.set_landscape()
        ws.set_paper(9)
        ws.fit_to_pages(1, 0)
        ws.set_footer("&L&8Synthetic data&R&8&A, page &P of &N")
        ws.write(0, 0, title, self.fmt(bold=True, font_size=14, font_color=HEAD))
        ws.write(1, 0, f"Reporting month: {self.month_name}  |  SYNTHETIC DATA", self.fmt(bold=True, font_color=MUTED))
        if note:
            ws.write(2, 0, note, self.fmt(font_color=MUTED))
        return ws

    def header_row(self, ws, row, labels, col=0, height=30):
        for i, label in enumerate(labels):
            align = "left" if label in TEXT_COLUMNS else "center" if label in CENTRED_COLUMNS else "right"
            indent = {"indent": 1} if label in ("Note", "Applies to", "Found by") else {}
            ws.write(row, col + i, label, self.fmt(bold=True, font_color="#FFFFFF", bg_color=HEAD,
                                                   text_wrap=True, align=align, **indent))
        if height:
            ws.set_row(row, height)

    def section(self, ws, row, text, col=0):
        ws.write(row, col, text, self.fmt(bold=True, font_size=11, font_color=HEAD))

    def formula(self, ws, row, col, text, value, style):
        if isinstance(value, (float, np.floating)) and math.isnan(value):
            value = ""
        ws.write_formula(row, col, text, style, value)

    def status_colours(self, ws, first_row, last_row, col):
        for word, (fill, ink) in STATUS_COLOURS.items():
            ws.conditional_format(first_row, col, last_row, col, {
                "type": "cell", "criteria": "==", "value": f'"{word}"',
                "format": self.book.add_format({"bg_color": fill, "font_color": ink, "bold": True})})

    def result(self, decrement, basis, slice_, month=None, product=ALL, channel=ALL, duration=ALL):
        return self.results[(decrement, basis, slice_, month or self.month, product, channel, duration)]

    # ---------- A/E formulas, shared by the A/E and Trend sheets ----------

    def ae_formulas(self, ws, row, first_col, a, e, r, **props):
        """A/E, interval low and high, and flag, from the cells `a` (actual) and `e` (expected)."""
        ae, low, high = (cell(row, first_col + i) for i in range(3))
        tail = "(1-confidence_level)/2"
        percent = self.fmt(PERCENT, **props)
        self.formula(ws, row, first_col, f'=IF({e}>0,{a}/{e},"")', r.ae, percent)
        self.formula(ws, row, first_col + 1,
                     f'=IF({e}>0,IF({a}=0,0,CHISQ.INV({tail},2*{a}))/(2*{e}),"")', r.ci_low, percent)
        self.formula(ws, row, first_col + 2,
                     f'=IF({e}>0,CHISQ.INV(1-{tail},2*{a}+2)/(2*{e}),"")', r.ci_high, percent)
        self.formula(ws, row, first_col + 3,
                     f'=IF({e}<min_expected,"Grey",IF({low}>1,"Red",IF({high}<1,"Green","Normal")))',
                     r.flag.capitalize(), self.fmt(align="center", **props))
        return ae

    # ---------- AE_Mortality and AE_Lapse ----------

    AE_COLUMNS = ["Product", "Channel", "Exposure\n(policy-years)", "Actual", "Expected", "A/E", "95% CI low",
                  "95% CI high", "Flag", "Credibility Z", "Credible A/E", "Actual amount\n(Rp million)",
                  "Expected amount\n(Rp million)", "A/E by amount"]
    INPUTS = [(2, "exposure", DECIMAL), (3, "actual", COUNT), (4, "expected", DECIMAL),
              (11, "actual_amount", MILLION), (12, "expected_amount", MILLION)]

    def ae_row(self, ws, row, labels, r, sums=None, **props):
        """One A/E line. `sums` maps a column letter to a total formula; None writes the values."""
        for col, label in enumerate(labels):
            ws.write(row, col, label, self.fmt(**props))
        for col, field, num in self.INPUTS:
            value = getattr(r, field)
            if sums:
                self.formula(ws, row, col, sums(cell(0, col)[:-1]), value, self.fmt(num, **props))
            else:
                ws.write_number(row, col, value, self.fmt(num, **props))
        ae = self.ae_formulas(ws, row, 5, cell(row, 3), cell(row, 4), r, **props)
        z = cell(row, 9)
        self.formula(ws, row, 9, f"=MIN(1,SQRT({cell(row, 3)}/full_credibility))", r.z, self.fmt(RATIO, **props))
        self.formula(ws, row, 10, f'=IF({cell(row, 4)}>0,{z}*{ae}+(1-{z}),"")', r.ae_credible,
                     self.fmt(PERCENT, **props))
        self.formula(ws, row, 13, f'=IF({cell(row, 12)}>0,{cell(row, 11)}/{cell(row, 12)},"")', r.ae_amount,
                     self.fmt(PERCENT, **props))

    def ae_grid(self, ws, row, title, decrement, basis):
        """Product x channel with subtotals. Returns the next free row and where each line is."""
        self.section(ws, row, title)
        self.header_row(ws, row + 1, self.AE_COLUMNS)
        row += 2
        top, where, subtotals = row, {}, []
        for product in PRODUCTS:
            start = row
            for channel in CHANNELS:
                self.ae_row(ws, row, (product, channel), self.result(
                    decrement, basis, "product_channel", product=product, channel=channel))
                row += 1
            self.ae_row(ws, row, (product, "All channels"), self.result(decrement, basis, "product", product=product),
                        sums=lambda c, a=start + 1, b=row: f"=SUM({c}{a}:{c}{b})", bold=True, top=1, top_color=RULE)
            where[product] = row
            subtotals.append(row + 1)
            row += 1
        bottom = row
        for channel in CHANNELS:
            self.ae_row(ws, row, ("All products", channel), self.result(decrement, basis, "channel", channel=channel),
                        sums=lambda c, n=row + 1: f"=SUMIFS({c}${top + 1}:{c}${bottom},$B${top + 1}:$B${bottom},$B{n})",
                        **({"top": 1, "top_color": RULE} if channel == CHANNELS[0] else {}))
            where[channel] = row
            row += 1
        self.ae_row(ws, row, ("Portfolio", "All channels"), self.result(decrement, basis, "total"),
                    sums=lambda c: "=" + "+".join(f"{c}{n}" for n in subtotals), bold=True, top=1, bottom=1)
        where[ALL] = row
        self.status_colours(ws, top, row, 8)
        return row + 2, where

    def ae_sheet(self, sheet, decrement, title, note):
        ws = self.head(sheet, title, note)
        ws.set_column(0, 1, 15)
        ws.set_column(2, 10, 11.5)
        ws.set_column(11, 12, 16)
        ws.set_column(13, 13, 11.5)
        ws.repeat_rows(5)
        # These patterns are intended: subtotals inside a column, and policy years kept as text
        ws.ignore_errors({"formula_range": "A1:N80", "formula_differs": "A1:N80", "number_stored_as_text": "A1:A80"})
        year = self.month[:4]
        row, ytd = self.ae_grid(ws, 4, f"Year to date, January to {self.month_name}", decrement, "ytd")
        ws.freeze_panes(6, 2)
        if decrement == "lapse":
            row, month = self.ae_grid(ws, row, self.month_name, decrement, "month")
            self.section(ws, row, f"By policy year, {year} to date")
            self.header_row(ws, row + 1, ["Policy year", *self.AE_COLUMNS[1:]])
            years = [k[6] for k in self.results if k[:4] == (decrement, "ytd", "duration", self.month)]
            years.sort(key=lambda d: int(d.rstrip("+")))
            for i, duration in enumerate(years):
                self.ae_row(ws, row + 2 + i, (duration, "All channels"),
                            self.result(decrement, "ytd", "duration", duration=duration))
            self.status_colours(ws, row + 2, row + 1 + len(years), 8)
        else:
            self.section(ws, row, f"{self.month_name}, whole portfolio (too few deaths a month to split further)")
            self.header_row(ws, row + 1, self.AE_COLUMNS)
            self.ae_row(ws, row + 2, ("Portfolio", "All channels"), self.result(decrement, "month", "total"))
            self.status_colours(ws, row + 2, row + 2, 8)
            month = {ALL: row + 2}
        return {"ytd": ytd, "month": month}

    # ---------- Trend ----------

    def trend_sheet(self):
        ws = self.head("Trend", "A/E by month, with 95% confidence interval",
                       "Mortality by product is charted year to date, because a single month has too few deaths. "
                       "A red marker means significantly above 100%.")
        left = 12                                   # the table starts here, the charts fill the space before it
        ws.set_column(0, left - 1, 10)
        ws.set_column(left, left + 1, 14)
        ws.set_column(left + 2, left + 15, 10)
        self.header_row(ws, 4, ["Study", "Segment", "Month", "Actual", "Expected", "A/E", "95% CI low", "95% CI high",
                                "Flag", "Actual YTD", "Expected YTD", "A/E YTD", "95% CI low YTD", "95% CI high YTD",
                                "Flag YTD", "Expected = 100%"], col=left)
        segments = [("mortality", "total", ALL, "month"), *(("mortality", "product", p, "ytd") for p in PRODUCTS),
                    ("lapse", "total", ALL, "month"), *(("lapse", "channel", c, "month") for c in CHANNELS)]
        highest = {}
        row, blocks = 5, []
        for decrement, slice_, name, basis in segments:
            where = {} if slice_ == "total" else {slice_: name}
            start, shown = row, []
            for month in self.months:
                now = self.result(decrement, "month", slice_, month, **where)
                ytd = self.result(decrement, "ytd", slice_, month, **where)
                ws.write(row, left, decrement.capitalize(), self.fmt())
                ws.write(row, left + 1, "Portfolio" if name == ALL else name, self.fmt())
                ws.write_datetime(row, left + 2, datetime.strptime(month, "%Y-%m"), self.fmt("yyyy-mm", align="center"))
                ws.write_number(row, left + 3, now.actual, self.fmt(COUNT))
                ws.write_number(row, left + 4, now.expected, self.fmt(DECIMAL))
                self.ae_formulas(ws, row, left + 5, cell(row, left + 3), cell(row, left + 4), now)
                for offset, field, num in ((9, "actual", COUNT), (10, "expected", DECIMAL)):
                    source = left + offset - 6
                    self.formula(ws, row, left + offset,
                                 f"=SUM({cell(start, source, row_abs=True)}:{cell(row, source)})",
                                 getattr(ytd, field), self.fmt(num))
                self.ae_formulas(ws, row, left + 11, cell(row, left + 9), cell(row, left + 10), ytd)
                ws.write_number(row, left + 15, 1, self.fmt("0%", font_color=MUTED))
                shown.append(now if basis == "month" else ytd)
                row += 1
            highest[decrement] = max([highest.get(decrement, 0)] + [r.ci_high for r in shown])
            blocks.append((decrement, name, basis, start, row - 1, shown))
        self.status_colours(ws, 5, row - 1, left + 8)
        self.status_colours(ws, 5, row - 1, left + 14)
        ws.autofilter(4, left, row - 1, left + 15)
        ws.freeze_panes(5, 0)
        ws.ignore_errors({"formula_range": "A1:AB200", "formula_differs": "A1:AB200"})
        per_study = len(blocks) // 2                # mortality on the left, lapse on the right
        for i, block in enumerate(blocks):
            chart = self.trend_chart(left, *block, top=math.ceil(highest[block[0]] * 2) / 2)
            ws.insert_chart(5 + 14 * (i % per_study), 6 * (i // per_study), chart, {"x_offset": 4, "y_offset": 4})
        ws.print_area(0, 0, 4 + 14 * per_study, left - 1)
        ws.set_portrait()
        ws.fit_to_pages(1, 1)

    def trend_chart(self, left, decrement, name, basis, start, end, shown, top):
        chart = self.book.add_chart({"type": "line"})
        first = left + (5 if basis == "month" else 11)
        months = ["Trend", start, left + 2, end, left + 2]

        def line(label, col, **style):
            chart.add_series({"name": label, "categories": months, "values": ["Trend", start, col, end, col], **style})

        thin = {"line": {"color": LIGHT_BLUE, "width": 1.25}, "marker": {"type": "none"}}
        line("Expected = 100%", left + 15, line={"color": MUTED, "width": 1.25, "dash_type": "dash"},
             marker={"type": "none"})
        line("95% interval", first + 1, **thin)
        line("95% interval, high", first + 2, **thin)
        red = {"border": {"color": RED}, "fill": {"color": RED}}
        line("A/E", first, line={"color": BLUE, "width": 2.25},
             marker={"type": "circle", "size": 7, "border": {"color": "#FFFFFF"}, "fill": {"color": BLUE}},
             points=[red if r.flag == "red" else None for r in shown])
        text = {"name": "Arial", "size": 8, "color": MUTED}
        segment = "portfolio" if name == ALL else name
        chart.set_title({"name": f"{decrement.capitalize()}, {segment}: A/E {'by month' if basis == 'month' else 'year to date'}",
                         "name_font": {"name": "Arial", "size": 10, "bold": True, "color": INK}, "overlay": False})
        chart.set_x_axis({"num_font": text, "num_format": "mmm", "text_axis": True, "line": {"color": RULE},
                          "label_position": "low"})
        chart.set_y_axis({"num_font": text, "num_format": "0%", "min": 0, "max": top, "line": {"none": True},
                          "major_gridlines": {"visible": True, "line": {"color": "#E7E7E7", "width": 0.75}}})
        chart.set_legend({"position": "bottom", "font": text, "delete_series": [2]})
        chart.set_chartarea({"border": {"color": "#E7E7E7"}})
        chart.set_size({"width": 400, "height": 272})
        return chart

    # ---------- Reserve_Movement ----------

    def reserve_sheet(self):
        ws = self.head("Reserve_Movement", "Movement of the net premium reserve",
                       "Rp billion; the check is in full rupiah. This is not a PSAK 117 liability (see Methodology).")
        ws.set_column(0, 0, 14)
        ws.set_column(1, 8, 13)
        labels = ["Month", "Opening reserve", "New business", "In-force change", "Released on death",
                  "Released on lapse", "Released on maturity", "Closing reserve", "Check (Rp)"]
        self.header_row(ws, 4, labels)
        ws.freeze_panes(5, 1)
        top = 5
        for i, r in enumerate(self.reserves.to_dict("records")):
            row = top + i
            ws.write(row, 0, r["month"], self.fmt())
            for col, name in enumerate(MOVEMENT, start=1):
                ws.write_number(row, col, int(r[name]), self.fmt(BILLION))
            self.formula(ws, row, 8, f"=SUM(B{row + 1}:G{row + 1})-H{row + 1}", int(r["check"]), self.fmt(COUNT))
        last = top + len(self.reserves) - 1
        row, bold = last + 1, dict(bold=True, top=1, bottom=1)
        ws.write(row, 0, "Year to date", self.fmt(**bold))
        self.formula(ws, row, 1, f"=B{top + 1}", int(self.reserves["opening"].iloc[0]), self.fmt(BILLION, **bold))
        for col, name in enumerate(MOVEMENT[1:-1], start=2):
            letter = cell(0, col)[:-1]
            self.formula(ws, row, col, f"=SUM({letter}{top + 1}:{letter}{last + 1})", int(self.reserves[name].sum()),
                         self.fmt(BILLION, **bold))
        self.formula(ws, row, 7, f"=H{last + 1}", int(self.reserves["closing"].iloc[-1]), self.fmt(BILLION, **bold))
        self.formula(ws, row, 8, f"=SUM(B{row + 1}:G{row + 1})-H{row + 1}", 0, self.fmt(COUNT, **bold))
        self.zero_check(ws, top, row, 8)
        return last

    def zero_check(self, ws, first_row, last_row, col):
        for criteria, word in (("==", "PASS"), ("!=", "FAIL")):
            fill, ink = STATUS_COLOURS[word]
            ws.conditional_format(first_row, col, last_row, col, {
                "type": "cell", "criteria": criteria, "value": 0,
                "format": self.book.add_format({"bg_color": fill, "font_color": ink, "bold": True})})

    # ---------- Data_Checks ----------

    def checks_sheet(self):
        ws = self.head("Data_Checks", "Data quality checks",
                       "PASS: nothing found. WARN: found and handled, or needs a look. FAIL: the in-force does not reconcile.")
        for col, width in enumerate((8, 30, 12, 10, 78, 48)):
            ws.set_column(col, col, width)
        self.header_row(ws, 4, ["Code", "Check", "Rows affected", "Status", "Detail", "Example policy_ids"])
        ws.freeze_panes(5, 0)
        for i, r in enumerate(self.checks.itertuples(index=False)):
            row = 5 + i
            ws.write(row, 0, r.code, self.fmt(bold=True))
            ws.write(row, 1, r.check, self.fmt())
            ws.write_number(row, 2, r.rows_affected, self.fmt(COUNT))
            ws.write(row, 3, r.status, self.fmt(align="center"))
            ws.write(row, 4, minus_signs(r.detail), self.fmt(text_wrap=True))
            ws.write(row, 5, r.example_policy_ids.replace(";", ", "), self.fmt(text_wrap=True))
        last = 4 + len(self.checks)
        self.status_colours(ws, 5, last, 3)
        return last

    # ---------- Assumptions ----------

    def assumptions_sheet(self):
        a, flags = self.cfg["assumptions"], self.cfg["flags"]
        ws = self.head("Assumptions", "Assumptions and built-in deviations",
                       "Blue: inputs from config.yaml and the assumption tables. Black: calculated.")
        ws.set_column(0, 0, 36)
        ws.set_column(1, 1, 13)
        ws.set_column(2, 2, 50)
        ws.set_column(3, 3, 3)
        ws.set_column(4, 6, 15)
        ws.set_column(7, 7, 3)
        ws.repeat_rows(4)
        note = self.fmt(font_color=MUTED, indent=1)
        ws.set_column(8, 11, 14)
        blue = "#0000FF"
        self.header_row(ws, 4, ["Parameter", "Value", "Note"])
        parameters = [
            ("Valuation interest", a["valuation_interest"], PERCENT, "Used for the net premium reserve", "valuation_interest"),
            ("Confidence level", flags["confidence_level"], "0%", "For the Garwood interval", "confidence_level"),
            ("Minimum expected events", flags["min_expected"], COUNT, "Below this the cell is grey", "min_expected"),
            ("Credibility z", flags["credibility_z"], "0.000", "90% probability", "credibility_z"),
            ("Credibility k", flags["credibility_k"], PERCENT, "Within 5% of the true value", "credibility_k"),
        ]
        row = 5
        for label, value, num, text, name in parameters:
            ws.write(row, 0, label, self.fmt())
            ws.write_number(row, 1, value, self.fmt(num, font_color=blue))
            ws.write(row, 2, text, note)
            self.book.define_name(name, f"=Assumptions!$B${row + 1}")
            row += 1
        ws.write(row, 0, "Claims for full credibility", self.fmt())
        self.formula(ws, row, 1, "=(credibility_z/credibility_k)^2",
                     (flags["credibility_z"] / flags["credibility_k"]) ** 2, self.fmt(DECIMAL))
        ws.write(row, 2, "n0 = (z / k)²", note)
        self.book.define_name("full_credibility", f"=Assumptions!$B${row + 1}")

        row += 2
        self.section(ws, row, "Deviations inserted in the simulated experience")
        self.header_row(ws, row + 1, ["Segment", "Multiplier", "Applies to"], height=None)
        row += 2
        for d in self.cfg["deviations"]:
            study = "mortality" if d["decrement"] == "death" else d["decrement"]
            ws.write(row, 0, ", ".join(d["where"].values()), self.fmt())
            ws.write_number(row, 1, d["multiplier"], self.fmt('0.00"x"', font_color=blue))
            ws.write(row, 2, f"{study.capitalize()}, from {d['from_month']}", note)
            row += 1
        row += 1
        self.section(ws, row, "Data errors inserted in the raw files (full year)")
        self.header_row(ws, row + 1, ["Error", "Rows", "Found by"], height=None)
        row += 2
        for name, n in self.cfg["data_errors"].items():
            ws.write(row, 0, name.replace("_", " ").capitalize(), self.fmt())
            ws.write_number(row, 1, n, self.fmt(COUNT, font_color=blue))
            ws.write(row, 2, FOUND_BY[name], note)
            row += 1

        ws.write(3, 4, a["mortality_label"], self.fmt(bold=True, font_color=HEAD))
        self.header_row(ws, 4, ["Age", "q male", "q female"], col=4)
        for i, age in enumerate(self.assume.q["M"].index):
            ws.write_number(5 + i, 4, age, self.fmt(COUNT))
            ws.write_number(5 + i, 5, self.assume.q["M"][age], self.fmt("0.000000", font_color=blue))
            ws.write_number(5 + i, 6, self.assume.q["F"][age], self.fmt("0.000000", font_color=blue))
        ws.write(3, 8, f"Yearly lapse rates ({a['lapse_label'].lower()})", self.fmt(bold=True, font_color=HEAD))
        self.header_row(ws, 4, ["Policy year", *self.assume.w.columns], col=8)
        for i, (duration, rates) in enumerate(self.assume.w.iterrows()):
            last = duration == self.assume.w.index.max()
            ws.write(5 + i, 8, f"{duration}+" if last else str(duration), self.fmt())
            for j, rate in enumerate(rates):
                ws.write_number(5 + i, 9 + j, rate, self.fmt(PERCENT, font_color=blue))
        ws.ignore_errors({"number_stored_as_text": "I6:I40"})
        ws.freeze_panes(5, 0)

    # ---------- Methodology ----------

    def methodology_sheet(self):
        ws = self.head("Methodology", "Methodology and limitations")
        ws.set_column(0, 0, 22)
        ws.set_column(1, 1, 120)
        self.header_row(ws, 3, ["Topic", "Description"], height=20)
        ws.freeze_panes(4, 0)
        source = self.cfg["assumptions"]
        topics = METHODOLOGY + [("Assumption tables", f"Mortality: {source['mortality_label']}. "
                                 f"Lapse: {source['lapse_label'].lower()}. Values are on the Assumptions sheet.")]
        for i, (topic, text) in enumerate(topics):
            ws.write(4 + i, 0, topic, self.fmt(bold=True, valign="top"))
            ws.write(4 + i, 1, text, self.fmt(text_wrap=True, valign="top"))
            ws.set_row(4 + i, 14 * math.ceil(len(text) / 135) + 8)

    # ---------- Summary ----------

    def summary_sheet(self, where, last_reserve_row, last_check_row):
        ws = self.head("Summary", "Monthly life insurance monitoring")
        ws.set_column(0, 0, 32)
        ws.set_column(1, 12, 11.5)

        ws.freeze_panes(2, 0)

        # Automatic commentary, most important first
        self.section(ws, 3, "Commentary (rule-based, see Methodology)")
        row = 4
        for sentence in self.commentary:
            ws.merge_range(row, 0, row, 12, sentence, self.fmt(text_wrap=True))
            ws.set_row(row, 14 * math.ceil(len(sentence) / 205) + 4)
            row += 1

        # A/E, month and year to date side by side
        row += 1
        self.section(ws, row, "Actual vs expected")
        band = self.fmt(bold=True, font_color=HEAD, align="center", bottom=1, bottom_color=RULE)
        ws.merge_range(row + 1, 1, row + 1, 6, self.month_name, band)
        ws.merge_range(row + 1, 7, row + 1, 12, "Year to date", band)
        columns = ["Actual", "Expected", "A/E", "95% CI low", "95% CI high", "Flag"]
        self.header_row(ws, row + 2, ["", *columns, *columns])
        row += 3
        top = row
        for study in ("mortality", "lapse"):
            sheet, noun = f"AE_{study.capitalize()}", {"mortality": "Mortality", "lapse": "Lapse"}[study]
            for amount in (False, True):
                ws.write(row, 0, f"{noun}, by {'amount (Rp million)' if amount else 'number of policies'}", self.fmt(bold=not amount))
                for basis, first in (("month", 1), ("ytd", 7)):
                    self.summary_ae(ws, row, first, sheet, where[study][basis][ALL], self.result(study, basis, "total"), amount)
                row += 1
        self.status_colours(ws, top, row - 1, 6)
        self.status_colours(ws, top, row - 1, 12)

        # Which segments drive the totals
        row += 1
        self.section(ws, row, "Where it comes from: year to date, by number of policies")
        self.header_row(ws, row + 1, ["Segment", *columns, "Credibility Z"])
        row += 2
        top = row
        for study, slice_, names in (("mortality", "product", PRODUCTS), ("lapse", "channel", CHANNELS)):
            for name in names:
                ws.write(row, 0, f"{study.capitalize()}, {name}", self.fmt())
                r = self.result(study, "ytd", slice_, **{slice_: name})
                sheet, source = f"AE_{study.capitalize()}", where[study]["ytd"][name]
                self.summary_ae(ws, row, 1, sheet, source, r, False)
                self.formula(ws, row, 7, f"={sheet}!{cell(source, 9)}", r.z, self.fmt(RATIO))
                row += 1
        self.status_colours(ws, top, row - 1, 6)

        # In force, reserve and data quality
        row += 1
        self.section(ws, row, f"Policies in force, {self.month_name}")
        self.section(ws, row, "Net premium reserve (Rp billion)", col=3)
        self.section(ws, row, "Data quality", col=8)
        row += 1
        m = inforce_movement(self.policies, self.events, self.month)
        inforce = [("Opening", m["opening"]), ("New policies", m["new"]), ("Deaths", -m["death"]),
                   ("Lapses", -m["lapse"]), ("Maturities", -m["maturity"])]
        signed = "#,##0;(#,##0);0"
        for i, (label, value) in enumerate(inforce):
            ws.write(row + i, 0, label, self.fmt())
            ws.write_number(row + i, 1, value, self.fmt(signed))
        ws.write(row + 5, 0, "Closing", self.fmt(bold=True, top=1))
        ws.write_number(row + 5, 1, m["closing"], self.fmt(COUNT, bold=True, top=1))
        ws.write(row + 6, 0, "Check (must be 0)", self.fmt(font_color=MUTED))
        self.formula(ws, row + 6, 1, f"=SUM(B{row + 1}:B{row + 5})-B{row + 6}", m["difference"], self.fmt(COUNT))
        self.zero_check(ws, row + 6, row + 6, 1)

        now = self.reserves.iloc[-1]
        labels = ["Opening", "New business", "In-force change", "Released on death", "Released on lapse",
                  "Released on maturity", "Closing"]
        for i, (label, name) in enumerate(zip(labels, MOVEMENT)):
            style = dict(bold=True, top=1) if name == "closing" else {}
            ws.write(row + i, 3, label, self.fmt(**style))
            ws.write_blank(row + i, 4, None, self.fmt(**style))
            self.formula(ws, row + i, 5, f"=Reserve_Movement!{cell(last_reserve_row, 1 + i)}", int(now[name]),
                         self.fmt(BILLION, **style))
        ws.write(row + 7, 3, "Check in Rp (must be 0)", self.fmt(font_color=MUTED))
        self.formula(ws, row + 7, 5, f"=Reserve_Movement!{cell(last_reserve_row, 8)}", int(now["check"]), self.fmt(COUNT))
        self.zero_check(ws, row + 7, row + 7, 5)

        status = f"Data_Checks!$D$6:$D${last_check_row + 1}"
        for i, word in enumerate(("PASS", "WARN", "FAIL")):
            ws.write(row + i, 8, f"Checks with status {word}", self.fmt())
            self.formula(ws, row + i, 11, f'=COUNTIF({status},"{word}")', int((self.checks["status"] == word).sum()),
                         self.fmt(COUNT))
        ws.write(row + 3, 8, "Rows with a problem", self.fmt(bold=True, top=1))
        for col in (9, 10):
            ws.write_blank(row + 3, col, None, self.fmt(top=1))
        self.formula(ws, row + 3, 11, f"=SUM(Data_Checks!$C$6:$C${last_check_row + 1})",
                     int(self.checks["rows_affected"].sum()), self.fmt(COUNT, bold=True, top=1))

    def summary_ae(self, ws, row, first, sheet, source, r, amount):
        """Six linked cells: actual, expected, A/E, interval and flag."""
        if amount:
            links = [(11, r.actual_amount, MILLION), (12, r.expected_amount, MILLION), (13, r.ae_amount, PERCENT)]
        else:
            links = [(3, r.actual, COUNT), (4, r.expected, DECIMAL), (5, r.ae, PERCENT), (6, r.ci_low, PERCENT),
                     (7, r.ci_high, PERCENT), (8, r.flag.capitalize(), None)]
        for i, (col, value, num) in enumerate(links):
            style = self.fmt(num, align="center") if num is None else self.fmt(num, bold=(i == 2))
            self.formula(ws, row, first + i, f"={sheet}!{cell(source, col)}", value, style)
        if amount:
            for i in (3, 4, 5):
                ws.write(row, first + i, "n/a", self.fmt(font_color=MUTED, align="right" if i < 5 else "center"))


def write_report(path, month, cfg, assume, policies, events, checks, ae, reserves, commentary):
    """Build the whole workbook for one reporting month."""
    report = Report(path, month, cfg, assume, policies, events, checks, ae, reserves, commentary)
    where = {
        "mortality": report.ae_sheet("AE_Mortality", "mortality", "Mortality: actual vs expected",
                                     "Read year to date. The interval and flag are for A/E by number of deaths."),
        "lapse": report.ae_sheet("AE_Lapse", "lapse", "Lapse: actual vs expected",
                                 "The interval and flag are for A/E by number of lapses."),
    }
    report.trend_sheet()
    last_reserve_row = report.reserve_sheet()
    last_check_row = report.checks_sheet()
    report.assumptions_sheet()
    report.methodology_sheet()
    report.summary_sheet(where, last_reserve_row, last_check_row)
    report.book.close()
    return path


def report_path(month):
    return ROOT / f"output/Monthly_Monitoring_{month}.xlsx"

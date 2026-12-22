"""Generate the Tableau workbook (RetainIQ_Executive_Dashboard.twb) from the CSV extracts.

Run:  pip install tableauhyperapi
      python dashboards/tableau/build_workbook.py      (after python -m retainiq.publish)

Status: the generated workbook opens in Tableau Public 2025.1 without errors,
but the rendered dashboard has not been reviewed or published yet.

A .twb is plain XML. Generating it keeps the dashboard reproducible: retrain,
publish, rebuild, and the workbook matches the data with no manual clicking.
Tableau Public publishes only extract-backed data sources, so the script also
writes one .hyper extract per CSV (Tableau's own format, via tableauhyperapi).
CSV and extract paths are absolute, so rebuild after moving or cloning the repo.
"""

import hashlib
import uuid
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import pandas as pd
from tableauhyperapi import (
    Connection, CreateMode, HyperProcess, Inserter, NOT_NULLABLE, NULLABLE, SqlType, TableDefinition,
    TableName, Telemetry,
)

HERE = Path(__file__).resolve().parent
OUT = HERE / "RetainIQ_Executive_Dashboard.twb"
EXTRACTS = HERE / "extracts"   # Tableau Public only publishes extract-backed sources
DASHBOARD = "RetainIQ Executive Dashboard"

BLUE, TEXT, MUTED = "#257de0", "#191919", "#666666"
CAPTION = ("Risk scores rank employees; they are not probabilities. The model reaches fewer leavers aged 50+ "
           "than under 30 (35% vs 71% at top 20%): use the list to prioritise outreach, never as the only "
           "route into retention programs. IBM HR Analytics dataset (fictional), n = 1,470.")

TYPES = {"int64": ("integer", 20, "Sum"), "float64": ("real", 5, "Sum"),
         "bool": ("boolean", 11, "Count"), "object": ("string", 129, "Count"),
         "str": ("string", 129, "Count")}

# Calculated fields: (datasource, internal name, caption, datatype, role, type, formula)
CALCS = [
    ("kpis", "Calculation_1001", "Replacement cost ($M at 50%)", "real", "measure", "quantitative",
     "ROUND(SUM([annual_payroll_of_leavers]) * 0.5 / 1000000, 2)"),
    ("employee_risk", "Calculation_1002", "High risk (top 20%)", "boolean", "dimension", "nominal",
     "[risk_percentile] >= 80"),
]


def _id(seed: str, n: int = 28) -> str:
    return hashlib.sha1(seed.encode()).hexdigest()[:n]


def _uuid() -> str:
    return "{" + str(uuid.uuid4()).upper() + "}"


def caption(name: str) -> str:
    return " ".join(w.capitalize() for w in name.split("_"))


HYPER_TYPES = {"integer": SqlType.big_int, "real": SqlType.double,
               "boolean": SqlType.bool, "string": SqlType.text}


def write_hyper(path: Path, df: pd.DataFrame, cols) -> None:
    """One table, Extract.Extract, the layout Tableau itself uses for extracts."""
    table = TableDefinition(TableName("Extract", "Extract"),
                            [TableDefinition.Column(c, HYPER_TYPES[dt](), NULLABLE) for c, dt, _, _ in cols])
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU) as hyper, \
            Connection(hyper.endpoint, str(path), CreateMode.CREATE_AND_REPLACE) as conn:
        conn.catalog.create_schema("Extract")
        conn.catalog.create_table(table)
        rows = [[None if pd.isna(v) else (v.item() if hasattr(v, "item") else v) for v in r]
                for r in df.itertuples(index=False)]
        with Inserter(conn, table) as ins:
            ins.add_rows(rows)
            ins.execute()


class Source:
    def __init__(self, stem: str):
        self.stem = stem
        self.file = f"{stem}.csv"
        self.name = f"federated.{_id('ds' + stem)}"
        self.conn = f"textscan.{_id('tx' + stem)}"
        self.obj = f"{self.file}_{_id('ob' + stem, 32).upper()}"
        self.df = pd.read_csv(HERE / self.file)
        self.cols = [(c, *TYPES[str(t)]) for c, t in self.df.dtypes.items()]
        self.hyper = EXTRACTS / f"{stem}.hyper"
        self.calcs = [c for c in CALCS if c[0] == stem]

    def role(self, col: str, datatype: str) -> tuple[str, str]:
        if col.endswith("_number"):
            return "dimension", "ordinal"
        if datatype in ("string", "boolean"):
            return "dimension", "nominal"
        return "measure", "quantitative"

    def column_def(self, col: str) -> str:
        """The <column> element for a raw or calculated field."""
        for _, name, cap, dt, role, typ, formula in self.calcs:
            if name == col:
                return (f"<column caption={quoteattr(cap)} datatype='{dt}' name='[{name}]' role='{role}' "
                        f"type='{typ}'><calculation class='tableau' formula={quoteattr(formula)} /></column>")
        dt = next(c[1] for c in self.cols if c[0] == col)
        role, typ = self.role(col, dt)
        return f"<column caption={quoteattr(caption(col))} datatype='{dt}' name='[{col}]' role='{role}' type='{typ}' />"

    def relation(self) -> str:
        cols = "".join(f"<column datatype='{dt}' name='{c}' ordinal='{i}' />"
                       for i, (c, dt, _, _) in enumerate(self.cols))
        return (f"<relation connection='{self.conn}' name='{self.file}' table='[{self.stem}#csv]' type='table'>"
                f"<columns character-set='UTF-8' header='yes' locale='en_US' separator=','>{cols}</columns>"
                f"</relation>")

    def extract_xml(self) -> str:
        records = []
        for i, (c, dt, rtype, agg) in enumerate(self.cols):
            extra = "<collation flag='0' name='LEN_RUS' />" if dt == "string" else ""
            records.append(
                f"<metadata-record class='column'><remote-name>{c}</remote-name><remote-type>{rtype}</remote-type>"
                f"<local-name>[{c}]</local-name><parent-name>[Extract]</parent-name>"
                f"<remote-alias>{c}</remote-alias><ordinal>{i}</ordinal><family>{self.file}</family>"
                f"<local-type>{dt}</local-type><aggregation>{agg}</aggregation>"
                f"<approx-count>{self.df[c].nunique()}</approx-count><contains-null>true</contains-null>"
                f"{extra}<object-id>[{self.obj}]</object-id></metadata-record>")
        stamp = datetime.now().strftime("%m/%d/%Y %I:%M:%S %p")
        return (
            "<extract count='-1' enabled='true' object-id='' units='records'>"
            "<connection access_mode='readonly' author-locale='en_US' class='hyper' "
            f"dbname={quoteattr(self.hyper.as_posix())} default-settings='hyper' schema='Extract' sslmode='' "
            f"tablename='Extract' update-time='{stamp}' username='tableau_internal_user'>"
            "<relation name='Extract' table='[Extract].[Extract]' type='table' />"
            f"<metadata-records>{''.join(records)}</metadata-records></connection></extract>"
        )

    def xml(self) -> str:
        records = ["<metadata-record class='capability'><remote-name /><remote-type>0</remote-type>"
                   f"<parent-name>[{self.file}]</parent-name><remote-alias /><aggregation>Count</aggregation>"
                   "<contains-null>true</contains-null><attributes>"
                   "<attribute datatype='string' name='character-set'>&quot;UTF-8&quot;</attribute>"
                   "<attribute datatype='string' name='collation'>&quot;en_US&quot;</attribute>"
                   "<attribute datatype='string' name='field-delimiter'>&quot;,&quot;</attribute>"
                   "<attribute datatype='string' name='header-row'>&quot;true&quot;</attribute>"
                   "<attribute datatype='string' name='locale'>&quot;en_US&quot;</attribute>"
                   "<attribute datatype='string' name='single-char'>&quot;&quot;</attribute>"
                   "</attributes></metadata-record>"]
        for i, (c, dt, rtype, agg) in enumerate(self.cols):
            extra = ("<scale>1</scale><width>1073741823</width><contains-null>true</contains-null>"
                     "<collation flag='0' name='LEN_RUS' />") if dt == "string" else "<contains-null>true</contains-null>"
            records.append(
                f"<metadata-record class='column'><remote-name>{c}</remote-name><remote-type>{rtype}</remote-type>"
                f"<local-name>[{c}]</local-name><parent-name>[{self.file}]</parent-name>"
                f"<remote-alias>{c}</remote-alias><ordinal>{i}</ordinal><local-type>{dt}</local-type>"
                f"<aggregation>{agg}</aggregation>{extra}<object-id>[{self.obj}]</object-id></metadata-record>")
        columns = [f"<column caption='{self.file}' datatype='table' "
                   f"name='[__tableau_internal_object_id__].[{self.obj}]' role='measure' type='quantitative' />"]
        columns += [self.column_def(c) for c, *_ in sorted(self.cols)]
        columns += [self.column_def(c[1]) for c in self.calcs]
        return (
            f"<datasource caption='{self.stem}' inline='true' name='{self.name}' version='18.1'>"
            "<connection class='federated'><named-connections>"
            f"<named-connection caption='{self.stem}' name='{self.conn}'>"
            f"<connection class='textscan' directory={quoteattr(HERE.as_posix())} filename='{self.file}' "
            "password='' server='' /></named-connection></named-connections>"
            f"{self.relation()}<metadata-records>{''.join(records)}</metadata-records></connection>"
            f"<aliases enabled='yes' />{''.join(columns)}{self.extract_xml()}"
            "<layout dim-ordering='alphabetic' measure-ordering='alphabetic' show-structure='true' />"
            "<semantic-values><semantic-value key='[Country].[Name]' value='&quot;United States&quot;' />"
            "</semantic-values>"
            f"<object-graph><objects><object caption='{self.file}' id='{self.obj}'>"
            f"<properties context=''>{self.relation()}</properties>"
            "<properties context='extract'><relation name='Extract' table='[Extract].[Extract]' type='table' />"
            "</properties></object></objects></object-graph></datasource>"
        )


# ---------- worksheets ----------

def instance(col: str, derivation: str, typ: str) -> tuple[str, str]:
    """(instance name, column-instance element). typ: qk / nk / ok."""
    prefix = {"Sum": "sum", "None": "none", "CountD": "ctd", "User": "usr"}[derivation]
    name = f"[{prefix}:{col}:{typ}]"
    long_type = {"qk": "quantitative", "nk": "nominal", "ok": "ordinal"}[typ]
    return name, (f"<column-instance column='[{col}]' derivation='{derivation}' name='{name}' "
                  f"pivot='key' type='{long_type}' />")


def worksheet(name: str, src: Source, title: str, uses: list, mark: str, *, rows: str = "", cols: str = "",
              encodings: str = "", label: str = "", sorts: str = "", filters: str = "",
              slices: str = "", color: str | None = None) -> str:
    """uses: [(column, derivation, typ)]. Shelf strings reference instances via {i0}, {i1}, ..."""
    insts = [instance(*u) for u in uses]
    refs = {f"i{k}": f"[{src.name}].{n}" for k, (n, _) in enumerate(insts)}
    deps = "".join(src.column_def(c) for c in dict.fromkeys(u[0] for u in uses))
    deps += "".join(el for _, el in insts)
    style = (f"<style><style-rule element='mark'><format attr='mark-color' value='{color}' />"
             "</style-rule></style>") if color else ""
    return (
        f"<worksheet name={quoteattr(name)}>"
        f"<layout-options><title><formatted-text><run fontcolor='{MUTED}' fontsize='10'>{escape(title)}</run>"
        "</formatted-text></title></layout-options>"
        "<table><view>"
        f"<datasources><datasource caption='{src.stem}' name='{src.name}' /></datasources>"
        f"<datasource-dependencies datasource='{src.name}'>{deps}</datasource-dependencies>"
        f"{filters.format(**refs)}{sorts.format(**refs)}{slices.format(**refs)}"
        "<aggregation value='true' /></view><style />"
        "<panes><pane selection-relaxation-option='selection-relaxation-allow'>"
        f"<view><breakdown value='auto' /></view><mark class='{mark}' />"
        f"<encodings>{encodings.format(**refs)}</encodings>"
        f"{label.format(**refs)}{style}</pane></panes>"
        f"<rows>{escape(rows.format(**refs))}</rows><cols>{escape(cols.format(**refs))}</cols>"
        f"</table><simple-id uuid='{_uuid()}' /></worksheet>"
    )


def nest(refs: list[str]) -> str:
    """Tableau's nested-dimension shelf syntax: ((a / b) / c) ..."""
    expr = refs[0]
    for r in refs[1:]:
        expr = f"({expr} / {r})"
    return expr


def big_number(prefix: str = "", suffix: str = "") -> str:
    return ("<customized-label><formatted-text>"
            f"<run bold='true' fontcolor='{TEXT}' fontsize='26'>{escape(prefix)}&lt;{{i0}}&gt;{escape(suffix)}</run>"
            "</formatted-text></customized-label>")


def high_risk_filter(idx: str) -> tuple[str, str]:
    f = (f"<filter class='categorical' column='{{{idx}}}'>"
         f"<groupfilter function='member' level='[none:Calculation_1002:nk]' member='true' "
         "user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate' />"
         "</filter>")
    return f, f"<slices><column>{{{idx}}}</column></slices>"


def build() -> str:
    kpis, emp = Source("kpis"), Source("employee_risk")
    role, tenure, dept = Source("attrition_by_job_role"), Source("attrition_by_tenure_band"), Source("risk_by_department")
    sources = [kpis, emp, role, tenure, dept]

    sheets = {}
    for sheet, col, title, suffix in [
        ("KPI Headcount", "headcount", "Headcount", ""),
        ("KPI Attrition", "attrition_rate_pct", "Attrition rate", "%"),
        ("KPI Early tenure", "early_tenure_attrition_rate_pct", "Attrition in first 2 years", "%"),
    ]:
        sheets[sheet] = worksheet(sheet, kpis, title, [(col, "Sum", "qk")], "Text",
                                  encodings="<text column='{i0}' />", label=big_number(suffix=suffix))
    sheets["KPI Replacement cost"] = worksheet(
        "KPI Replacement cost", kpis, "Replacement cost of leavers (50% of salary)",
        [("Calculation_1001", "User", "qk")], "Text",
        encodings="<text column='{i0}' />", label=big_number(prefix="$", suffix="M"))
    f, s = high_risk_filter("i1")
    sheets["KPI High risk"] = worksheet(
        "KPI High risk", emp, "High-risk employees (top 20%)",
        [("employee_number", "CountD", "qk"), ("Calculation_1002", "None", "nk")], "Text",
        encodings="<text column='{i0}' />", label=big_number(), filters=f, slices=s)

    sheets["Attrition by role"] = worksheet(
        "Attrition by role", role, "Attrition rate by job role (%)",
        [("job_role_name", "None", "nk"), ("attrition_rate_pct", "Sum", "qk"), ("headcount", "Sum", "qk")], "Bar",
        rows="{i0}", cols="{i1}", encodings="<tooltip column='{i2}' />", color=BLUE,
        sorts="<sort class='computed' column='{i0}' direction='DESC' using='{i1}' />")
    sheets["Attrition by tenure"] = worksheet(
        "Attrition by tenure", tenure, "Attrition rate by years at company (%)",
        [("tenure_band", "None", "nk"), ("attrition_rate_pct", "Sum", "qk"), ("band_order", "Sum", "qk"),
         ("headcount", "Sum", "qk")], "Bar",
        rows="{i1}", cols="{i0}", encodings="<tooltip column='{i3}' />", color=BLUE,
        sorts="<sort class='computed' column='{i0}' direction='ASC' using='{i2}' />")
    sheets["High risk by department"] = worksheet(
        "High risk by department", dept, "Share of department in the top 20% risk group (%)",
        [("department", "None", "nk"), ("high_risk_pct", "Sum", "qk"), ("high_risk", "Sum", "qk")], "Bar",
        rows="{i0}", cols="{i1}", encodings="<tooltip column='{i2}' />", color=BLUE,
        sorts="<sort class='computed' column='{i0}' direction='DESC' using='{i1}' />")
    f, s = high_risk_filter("i8")
    sheets["Outreach list"] = worksheet(
        "Outreach list", emp, "Outreach list: top 20% by risk, with the 3 factors raising each score",
        [("risk_rank", "None", "ok"), ("employee_number", "None", "ok"), ("department", "None", "nk"),
         ("job_role", "None", "nk"), ("reason_1", "None", "nk"), ("reason_2", "None", "nk"),
         ("reason_3", "None", "nk"), ("risk_percentile", "Sum", "qk"), ("Calculation_1002", "None", "nk")],
        "Text", rows=nest([f"{{i{k}}}" for k in range(7)]),
        encodings="<text column='{i7}' />", filters=f, slices=s)

    # Dashboard: tiled grid in 1/100,000 units of a fixed 1200 x 900 canvas.
    W = 100000
    zones, zid = [], 2
    def zone(name, x, y, w, h):
        nonlocal zid
        zones.append(f"<zone h='{h}' id='{zid}' name={quoteattr(name)} w='{w}' x='{x}' y='{y}' />")
        zid += 1
    zones.append(f"<zone h='6000' id='{zid}' type-v2='title' w='{W}' x='0' y='0' />")
    zid += 1
    kpi_names = ["KPI Headcount", "KPI Attrition", "KPI Replacement cost", "KPI High risk", "KPI Early tenure"]
    for i, n in enumerate(kpi_names):
        zone(n, i * 20000, 6000, 20000, 14000)
    zone("Attrition by role", 0, 20000, 40000, 36000)
    zone("Attrition by tenure", 40000, 20000, 30000, 36000)
    zone("High risk by department", 70000, 20000, 30000, 36000)
    zone("Outreach list", 0, 56000, W, 38000)
    zones.append(f"<zone h='6000' id='{zid}' type-v2='text' w='{W}' x='0' y='94000'>"
                 f"<formatted-text><run fontcolor='{MUTED}' fontsize='9'>{escape(CAPTION)}</run></formatted-text>"
                 "</zone>")
    dashboard = (
        f"<dashboard name={quoteattr(DASHBOARD)}><style />"
        "<size maxheight='900' maxwidth='1200' minheight='900' minwidth='1200' sizing-mode='fixed' />"
        f"<zones><zone h='{W}' id='1' type-v2='layout-basic' w='{W}' x='0' y='0'>{''.join(zones)}</zone></zones>"
        f"<simple-id uuid='{_uuid()}' /></dashboard>"
    )

    cards = ("<cards><edge name='left'><strip size='160'><card type='pages' /><card type='filters' />"
             "<card type='marks' /></strip></edge><edge name='top'><strip size='2147483647'>"
             "<card type='columns' /></strip><strip size='2147483647'><card type='rows' /></strip>"
             "<strip size='30'><card type='title' /></strip></edge></cards>")
    windows = "".join(f"<window class='worksheet' name={quoteattr(n)}>{cards}<simple-id uuid='{_uuid()}' /></window>"
                      for n in sheets)
    viewpoints = "".join(f"<viewpoint name={quoteattr(n)} />" for n in sheets)
    windows += (f"<window class='dashboard' maximized='true' name={quoteattr(DASHBOARD)}>"
                f"<viewpoints>{viewpoints}</viewpoints><active id='-1' /><simple-id uuid='{_uuid()}' /></window>")

    return (
        "<?xml version='1.0' encoding='utf-8' ?>\n\n"
        "<workbook original-version='18.1' source-build='2025.1.0 (20251.25.0313.2002)' source-platform='win' "
        "version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>"
        "<document-format-change-manifest><AnimationOnByDefault /><MarkAnimation /><ObjectModelEncapsulateLegacy />"
        "<ObjectModelExtractV2 /><ObjectModelTableType /><SchemaViewerObjectModel /><SheetIdentifierTracking />"
        "<WindowsPersistSimpleIdentifiers /></document-format-change-manifest>"
        "<preferences><preference name='ui.encoding.shelf.height' value='24' />"
        "<preference name='ui.shelf.height' value='26' /></preferences>"
        f"<datasources>{''.join(s.xml() for s in sources)}</datasources>"
        f"<worksheets>{''.join(sheets.values())}</worksheets>"
        f"<dashboards>{dashboard}</dashboards>"
        f"<windows source-height='44'>{windows}</windows>"
        "</workbook>\n"
    )


def main() -> None:
    EXTRACTS.mkdir(exist_ok=True)
    for stem in ["kpis", "employee_risk", "attrition_by_job_role", "attrition_by_tenure_band", "risk_by_department"]:
        src = Source(stem)
        write_hyper(src.hyper, src.df, src.cols)
        print(f"wrote {src.hyper.name} ({len(src.df)} rows)")
    xml = build()
    OUT.write_text(xml, encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()

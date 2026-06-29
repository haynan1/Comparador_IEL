from __future__ import annotations

import os
import json
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

import pandas as pd
from flask import Flask, flash, redirect, render_template, request, send_file, url_for
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from werkzeug.utils import secure_filename


BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
EXPORT_DIR = BASE_DIR / "exports"
HISTORY_FILE = EXPORT_DIR / "history.json"
ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".xlsm", ".xlsb", ".ods", ".csv"}
FIELDS = ["cpf", "nome", "status", "inicio", "fim"]
FIELD_LABELS = {
    "cpf": "CPF",
    "nome": "Nome",
    "status": "Status",
    "inicio": "Inicio",
    "fim": "Fim",
}
EXPORT_GROUPS = {
    "geral": {"sheet": "Geral", "title": "Comparação geral de contratos"},
    "excedidos": {"sheet": "Excedidos", "title": "Contratos que ultrapassaram 2 anos"},
    "dentro": {"sheet": "Dentro_Prazo", "title": "Contratos dentro do prazo"},
}
REQUIRED_FIELDS = {
    "cpf": {"cpf", "documento", "cpf servidor", "cpf_servidor"},
    "nome": {"nome", "servidor", "nome servidor", "nome_servidor"},
    "status": {"status", "situacao", "situacao contrato", "situação", "situação contrato"},
    "inicio": {"inicio", "início", "data inicio", "data início", "inicio contrato", "início contrato"},
    "fim": {"fim", "data fim", "termino", "término", "final", "data termino", "data término"},
}

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "comparador-iel-dev")
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024


def load_history() -> list[dict]:
    if not HISTORY_FILE.exists():
        return []
    try:
        with HISTORY_FILE.open("r", encoding="utf-8") as history:
            data = json.load(history)
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def save_history(history: list[dict]) -> None:
    EXPORT_DIR.mkdir(exist_ok=True)
    with HISTORY_FILE.open("w", encoding="utf-8") as file:
        json.dump(history, file, ensure_ascii=False, indent=2)


def add_history_entry(
    export_id: str,
    total_count: int,
    exceeded_count: int,
    within_count: int,
    mode: str,
    selected_status_label: str,
) -> None:
    today_label = date.today().strftime("%d/%m/%Y")
    labels = {
        "today": f"Somente até hoje ({today_label})",
        "final_date": "Data final da planilha",
    }
    history = load_history()
    history.insert(
        0,
        {
            "export_id": export_id,
            "created_at": datetime.now().strftime("%d/%m/%Y %H:%M"),
            "total_count": total_count,
            "exceeded_count": exceeded_count,
            "within_count": within_count,
            "comparison_mode": labels.get(mode, "Somente até hoje"),
            "selected_status": selected_status_label,
        },
    )
    save_history(history[:50])


def clear_records() -> None:
    for directory in [UPLOAD_DIR, EXPORT_DIR]:
        directory.mkdir(exist_ok=True)
        for path in directory.iterdir():
            if path.name == ".gitkeep":
                continue
            if path.is_file():
                path.unlink(missing_ok=True)


def base_context(**context):
    defaults = {
        "history": load_history(),
        "today_label": date.today().strftime("%d/%m/%Y"),
        "field_labels": FIELD_LABELS,
        "analysis_report": [],
        "status_values": [],
        "selected_status_label": "Todos",
        "selected_status": None,
    }
    defaults.update(context)
    return defaults


def result_path(export_id: str) -> Path:
    return EXPORT_DIR / f"comparacao_resultado_{export_id}.json"


def save_result_payload(export_id: str, payload: dict) -> None:
    EXPORT_DIR.mkdir(exist_ok=True)
    with result_path(export_id).open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)


def load_result_payload(export_id: str) -> dict | None:
    if not re.fullmatch(r"[a-f0-9]{32}", export_id):
        return None
    path = result_path(export_id)
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as file:
            payload = json.load(file)
        return payload if isinstance(payload, dict) else None
    except (json.JSONDecodeError, OSError):
        return None


def selected_statuses_from_form(form) -> list[str]:
    selected = [status for status in form.getlist("status_filter") if status]
    if not selected or "__all__" in selected:
        return []
    return selected


def format_status_selection(selected_statuses: list[str]) -> str:
    return "Todos" if not selected_statuses else ", ".join(selected_statuses)


def normalize_text(value: object) -> str:
    text = "" if value is None else str(value)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", " ", text).strip().lower()
    text = text.replace("situa o", "situacao")
    text = text.replace("in cio", "inicio")
    text = text.replace("t rmino", "termino")
    return text


def normalize_cpf(value: object) -> str:
    if pd.isna(value):
        return ""
    text = str(value).strip()
    if re.fullmatch(r"\d+\.0", text):
        text = text[:-2]
    digits = re.sub(r"\D", "", text)
    return digits.zfill(11) if digits else ""


def allowed_file(filename: str) -> bool:
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def read_spreadsheet(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(path, sep=None, engine="python", dtype=str)
    if suffix == ".xlsb":
        return pd.read_excel(path, engine="pyxlsb", dtype=str)
    if suffix == ".ods":
        return pd.read_excel(path, engine="odf", dtype=str)
    if suffix == ".xls":
        return pd.read_excel(path, engine="xlrd", dtype=str)
    return pd.read_excel(path, dtype=str)


def auto_map_columns(columns: list[str]) -> dict[str, str]:
    normalized = {normalize_text(column): column for column in columns}
    mapping: dict[str, str] = {}

    for field, aliases in REQUIRED_FIELDS.items():
        normalized_aliases = {normalize_text(alias) for alias in aliases}
        for normalized_name, original_name in normalized.items():
            if normalized_name in normalized_aliases:
                mapping[field] = original_name
                break

    return mapping


def uploaded_path(saved_name: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}_.+", saved_name):
        raise ValueError("Arquivo temporário inválido.")
    path = (UPLOAD_DIR / saved_name).resolve()
    upload_root = UPLOAD_DIR.resolve()
    if upload_root not in path.parents:
        raise ValueError("Arquivo temporário inválido.")
    if not path.exists():
        raise ValueError("Arquivo temporário não encontrado. Envie a planilha novamente.")
    return path


def inspect_uploads(files: list) -> list[dict]:
    inspected = []

    for file_storage in files:
        if not file_storage or not file_storage.filename:
            continue
        if not allowed_file(file_storage.filename):
            raise ValueError(f"Formato não aceito: {file_storage.filename}")

        saved_name = f"{uuid4().hex}_{secure_filename(file_storage.filename)}"
        path = UPLOAD_DIR / saved_name
        file_storage.save(path)

        frame = read_spreadsheet(path)
        columns = [str(column).strip() for column in frame.columns]
        frame.columns = columns
        preview = frame.head(3).fillna("").astype(str).to_dict(orient="records")
        mapping = auto_map_columns(columns)
        status_values: list[str] = []
        if "status" in mapping:
            status_values = sorted(
                value
                for value in frame[mapping["status"]].fillna("").astype(str).str.strip().unique().tolist()
                if value
            )

        inspected.append(
            {
                "original_name": file_storage.filename,
                "saved_name": saved_name,
                "columns": columns,
                "mapping": mapping,
                "preview": preview,
                "status_values": status_values,
            }
        )

    if not inspected:
        raise ValueError("Anexe pelo menos uma planilha para comparar.")

    return inspected


def prepare_contracts_from_mapping(form) -> tuple[pd.DataFrame, list[dict]]:
    frames = []
    report = []
    file_count = int(form.get("file_count", "0"))
    comparison_date_mode = form.get("comparison_date_mode", "today")
    if comparison_date_mode not in {"today", "final_date"}:
        comparison_date_mode = "today"
    today = pd.Timestamp(date.today())

    for index in range(file_count):
        saved_name = form.get(f"file_{index}_saved", "")
        original_name = form.get(f"file_{index}_original", saved_name)
        path = uploaded_path(saved_name)
        frame = read_spreadsheet(path)
        frame.columns = [str(column).strip() for column in frame.columns]

        mapping = {field: form.get(f"file_{index}_{field}", "") for field in FIELDS}
        missing = [FIELD_LABELS[field] for field, column in mapping.items() if column not in frame.columns]
        if missing:
            raise ValueError(f"Mapeamento incompleto em {original_name}: {', '.join(missing)}.")

        selected = frame[[mapping[field] for field in FIELDS]].copy()
        selected.columns = FIELDS
        selected["arquivo_origem"] = original_name
        selected["linha_origem"] = selected.index + 2
        frames.append(selected)

    if not frames:
        raise ValueError("Nenhum arquivo foi informado para comparação.")

    contracts = pd.concat(frames, ignore_index=True)
    contracts["cpf"] = contracts["cpf"].apply(normalize_cpf)
    contracts["nome"] = contracts["nome"].fillna("").astype(str).str.strip()
    contracts["status"] = contracts["status"].fillna("").astype(str).str.strip()
    contracts["inicio"] = pd.to_datetime(contracts["inicio"], dayfirst=True, errors="coerce")
    contracts["fim"] = pd.to_datetime(contracts["fim"], dayfirst=True, errors="coerce")

    empty_cpf = contracts["cpf"].eq("")
    invalid_start = contracts["inicio"].isna()
    invalid_end = contracts["fim"].isna()
    inverted_dates = contracts["fim"].notna() & contracts["inicio"].notna() & (contracts["fim"] < contracts["inicio"])

    for _, row in contracts[empty_cpf].head(50).iterrows():
        report.append(
            {
                "type": "error",
                "message": f"{row['arquivo_origem']} linha {int(row['linha_origem'])}: CPF vazio ou inválido. Registro ignorado.",
            }
        )
    for _, row in contracts[invalid_start].head(50).iterrows():
        report.append(
            {
                "type": "error",
                "message": f"{row['arquivo_origem']} linha {int(row['linha_origem'])}: data de início inválida. Registro ignorado.",
            }
        )
    for _, row in contracts[inverted_dates].head(50).iterrows():
        report.append(
            {
                "type": "warning",
                "message": f"{row['arquivo_origem']} linha {int(row['linha_origem'])}: data final menor que a inicial. O período foi zerado.",
            }
        )
    if invalid_end.any():
        report.append(
            {
                "type": "warning",
                "message": f"{int(invalid_end.sum())} registro(s) sem data final válida foram calculados pela data de referência escolhida.",
            }
        )

    contracts["fim_calculado"] = contracts["fim"].fillna(today)
    if comparison_date_mode == "today":
        contracts["fim_calculado"] = contracts["fim_calculado"].clip(upper=today)
    contracts = contracts[contracts["cpf"].ne("") & contracts["inicio"].notna()].copy()

    if contracts.empty:
        raise ValueError("Nenhum registro válido foi encontrado. Confira CPF e data de início.")

    selected_statuses = selected_statuses_from_form(form)
    if selected_statuses:
        before_filter = len(contracts)
        contracts = contracts[contracts["status"].isin(selected_statuses)].copy()
        selected_status_label = format_status_selection(selected_statuses)
        report.append(
            {
                "type": "info",
                "message": f"Filtro de status aplicado: {selected_status_label}. {before_filter - len(contracts)} registro(s) ficaram fora da comparação.",
            }
        )
        if contracts.empty:
            raise ValueError("Nenhum registro restou após aplicar o filtro de Status.")

    duplicate_counts = contracts["cpf"].value_counts()
    duplicate_counts = duplicate_counts[duplicate_counts > 1]
    for cpf, count in duplicate_counts.head(50).items():
        report.append(
            {
                "type": "info",
                "message": f"CPF duplicado encontrado: {cpf} aparece em {int(count)} registro(s) e será considerado na comparação.",
            }
        )

    contracts["dias_contrato"] = (contracts["fim_calculado"] - contracts["inicio"]).dt.days + 1
    contracts["dias_contrato"] = contracts["dias_contrato"].clip(lower=0)
    return contracts, report


def summarize_contracts(contracts: pd.DataFrame) -> pd.DataFrame:
    rows = []

    for cpf, group in contracts.groupby("cpf"):
        intervals = (
            group[["inicio", "fim_calculado"]]
            .sort_values(["inicio", "fim_calculado"])
            .itertuples(index=False, name=None)
        )
        merged: list[list[pd.Timestamp]] = []
        for start, end in intervals:
            if end < start:
                end = start
            if not merged or start > merged[-1][1] + pd.Timedelta(days=1):
                merged.append([start, end])
            elif end > merged[-1][1]:
                merged[-1][1] = end

        total_days = sum((end - start).days + 1 for start, end in merged)
        latest = group.sort_values(["fim_calculado", "inicio"]).iloc[-1]
        rows.append(
            {
                "cpf": cpf,
                "nome": latest["nome"],
                "status_atual": latest["status"],
                "primeiro_inicio": min(start for start, _ in merged),
                "ultimo_fim": max(end for _, end in merged),
                "total_dias": total_days,
                "qtd_contratos": len(group),
                "arquivos": ", ".join(sorted(set(group["arquivo_origem"]))),
            }
        )

    return pd.DataFrame(rows)


def compare_contracts(contracts: pd.DataFrame, limit_years: float = 2) -> pd.DataFrame:
    limit_days = int(limit_years * 365)
    grouped = summarize_contracts(contracts).sort_values(["total_dias", "nome"], ascending=[False, True])
    grouped["total_anos"] = (grouped["total_dias"] / 365).round(2)
    grouped["ultrapassou_2_anos"] = grouped["total_dias"] > limit_days
    grouped["dias_excedentes"] = (grouped["total_dias"] - limit_days).clip(lower=0)
    grouped["primeiro_inicio"] = grouped["primeiro_inicio"].dt.strftime("%d/%m/%Y")
    grouped["ultimo_fim"] = grouped["ultimo_fim"].dt.strftime("%d/%m/%Y")
    grouped["resultado"] = grouped["ultrapassou_2_anos"].map(
        {True: "Ultrapassou 2 anos", False: "Dentro do limite"}
    )
    return grouped[
        [
            "cpf",
            "nome",
            "status_atual",
            "primeiro_inicio",
            "ultimo_fim",
            "qtd_contratos",
            "total_dias",
            "total_anos",
            "dias_excedentes",
            "resultado",
            "arquivos",
        ]
    ]


def filtered_result(result: pd.DataFrame, group: str) -> pd.DataFrame:
    if group == "excedidos":
        return result[result["resultado"] == "Ultrapassou 2 anos"].copy()
    if group == "dentro":
        return result[result["resultado"] == "Dentro do limite"].copy()
    return result.copy()


def save_excel(result: pd.DataFrame, export_id: str, group: str) -> Path:
    path = EXPORT_DIR / f"comparacao_{group}_{export_id}.xlsx"
    sheet_name = EXPORT_GROUPS[group]["sheet"]
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        result.to_excel(writer, index=False, sheet_name=sheet_name)
        worksheet = writer.sheets[sheet_name]
        worksheet.freeze_panes = "A2"
        for column_cells in worksheet.columns:
            max_length = max(len(str(cell.value or "")) for cell in column_cells)
            worksheet.column_dimensions[column_cells[0].column_letter].width = min(max_length + 2, 45)
    return path


def save_pdf(result: pd.DataFrame, export_id: str, group: str) -> Path:
    path = EXPORT_DIR / f"comparacao_{group}_{export_id}.pdf"
    doc = SimpleDocTemplate(
        str(path),
        pagesize=landscape(A4),
        rightMargin=18,
        leftMargin=18,
        topMargin=18,
        bottomMargin=18,
    )
    styles = getSampleStyleSheet()
    story = [
        Paragraph(EXPORT_GROUPS[group]["title"], styles["Title"]),
        Paragraph(f"Gerado em {datetime.now().strftime('%d/%m/%Y %H:%M')}", styles["Normal"]),
        Spacer(1, 10),
    ]

    pdf_columns = [
        "cpf",
        "nome",
        "status_atual",
        "primeiro_inicio",
        "ultimo_fim",
        "qtd_contratos",
        "total_dias",
        "total_anos",
        "dias_excedentes",
        "resultado",
    ]
    data = [pdf_columns] + result[pdf_columns].astype(str).values.tolist()
    table = Table(data, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#d1d5db")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(table)
    doc.build(story)
    return path


def save_exports(result: pd.DataFrame, export_id: str) -> None:
    for group in EXPORT_GROUPS:
        data = filtered_result(result, group)
        save_excel(data, export_id, group)
        save_pdf(data, export_id, group)


@app.route("/", methods=["GET"])
def index():
    return render_template("upload.html", **base_context(active_page="upload"))


@app.route("/inspect", methods=["POST"])
def inspect():
    try:
        files = inspect_uploads(request.files.getlist("files"))
        status_values = sorted(
            {
                status
                for file in files
                for status in file.get("status_values", [])
            }
        )
        return render_template(
            "review.html",
            **base_context(active_page="upload", files=files, status_values=status_values),
        )
    except Exception as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))


@app.route("/compare", methods=["POST"])
def compare():
    try:
        comparison_date_mode = request.form.get("comparison_date_mode", "today")
        comparison_mode_label = (
            f"Somente até hoje ({date.today().strftime('%d/%m/%Y')})"
            if comparison_date_mode == "today"
            else "Data final da planilha"
        )
        contracts, analysis_report = prepare_contracts_from_mapping(request.form)
        result = compare_contracts(contracts)
        export_id = uuid4().hex
        save_exports(result, export_id)
        exceeded_count = int((result["resultado"] == "Ultrapassou 2 anos").sum())
        within_count = int((result["resultado"] == "Dentro do limite").sum())
        selected_statuses = selected_statuses_from_form(request.form)
        selected_status_label = format_status_selection(selected_statuses)
        add_history_entry(export_id, len(result), exceeded_count, within_count, comparison_date_mode, selected_status_label)
        save_result_payload(
            export_id,
            {
                "result": json.loads(result.to_json(orient="records", force_ascii=False)),
                "export_id": export_id,
                "exceeded_count": exceeded_count,
                "within_count": within_count,
                "total_count": len(result),
                "comparison_mode_label": comparison_mode_label,
                "analysis_report": analysis_report,
                "selected_status_label": selected_status_label,
                "created_at": datetime.now().strftime("%d/%m/%Y %H:%M"),
            },
        )
        return redirect(url_for("result_page", export_id=export_id))
    except Exception as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))


@app.route("/resultado/<export_id>")
def result_page(export_id: str):
    payload = load_result_payload(export_id)
    if payload is None:
        flash("Resultado não encontrado. Gere uma nova comparação.", "error")
        return redirect(url_for("index"))
    return render_template("result.html", **base_context(active_page="result", **payload))


@app.route("/historico")
def history_page():
    return render_template("history.html", **base_context(active_page="history"))


@app.route("/clear-records", methods=["POST"])
def clear_records_route():
    clear_records()
    flash("Histórico, uploads temporários e exportações foram limpos.", "success")
    return redirect(url_for("history_page"))


@app.route("/download/<export_id>/<group>/<kind>")
def download(export_id: str, group: str, kind: str):
    if not re.fullmatch(r"[a-f0-9]{32}", export_id):
        flash("Arquivo de exportação inválido.", "error")
        return redirect(url_for("index"))
    if group not in EXPORT_GROUPS:
        flash("Grupo de exportação inválido.", "error")
        return redirect(url_for("index"))

    extension = "xlsx" if kind == "excel" else "pdf" if kind == "pdf" else None
    if extension is None:
        flash("Tipo de exportação inválido.", "error")
        return redirect(url_for("index"))

    path = EXPORT_DIR / f"comparacao_{group}_{export_id}.{extension}"
    if not path.exists():
        flash("Exportação não encontrada. Gere uma nova comparação.", "error")
        return redirect(url_for("index"))

    return send_file(path, as_attachment=True, download_name=path.name)


@app.route("/download-selected")
def download_selected():
    export_id = request.args.get("export_id", "")
    group = request.args.get("group", "")
    kind = request.args.get("kind", "")
    return download(export_id, group, kind)


if __name__ == "__main__":
    UPLOAD_DIR.mkdir(exist_ok=True)
    EXPORT_DIR.mkdir(exist_ok=True)
    app.run(debug=True, port=int(os.environ.get("PORT", "5000")))

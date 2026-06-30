from __future__ import annotations

import os
import json
import re
import secrets
import unicodedata
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4
from xml.sax.saxutils import escape

import pandas as pd
from flask import Flask, flash, redirect, render_template, request, send_file, url_for
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from werkzeug.utils import secure_filename


BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
EXPORT_DIR = BASE_DIR / "exports"
HISTORY_FILE = EXPORT_DIR / "history.json"
ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".xlsm", ".xlsb", ".ods", ".csv"}
CORE_FIELDS = ["cpf", "nome", "status", "inicio", "fim"]
OPTIONAL_FIELDS = ["tce"]
FIELDS = CORE_FIELDS + OPTIONAL_FIELDS
FIELD_LABELS = {
    "cpf": "CPF",
    "nome": "Nome",
    "status": "Status",
    "inicio": "Inicio",
    "fim": "Fim",
    "tce": "TCE",
}
EXPORT_GROUPS = {
    "geral": {"sheet": "Geral", "title": "Comparação geral de contratos"},
    "excedidos": {"sheet": "Excedidos", "title": "Contratos que ultrapassaram o limite"},
    "detalhes_excedidos": {"sheet": "Detalhes_Excedidos", "title": "Detalhamento dos contratos excedidos"},
    "dentro": {"sheet": "Dentro_Prazo", "title": "Contratos dentro do prazo"},
    "detalhes_dentro": {"sheet": "Detalhes_Dentro", "title": "Detalhamento dos contratos dentro do prazo"},
}
# Grupos de detalhamento por servidor e a chave do payload de onde cada um lê os dados.
DETAIL_GROUPS = {
    "detalhes_excedidos": "exceeded_details",
    "detalhes_dentro": "within_details",
}
RESULT_EXPORT_INTERNAL_COLUMNS = ["tces"]
DEFAULT_LIMIT_YEARS = 2
# Média de dias por ano considerando bissextos (365 dias + 1/4 de dia).
# Evita o desvio sistemático de ~1 dia a cada 4 anos que ocorre com o valor fixo 365.
DAYS_PER_YEAR = 365.25
REQUIRED_FIELDS = {
    "cpf": {"cpf", "documento", "cpf servidor", "cpf_servidor"},
    "nome": {"nome", "servidor", "nome servidor", "nome_servidor"},
    "status": {"status", "situacao", "situacao contrato", "situação", "situação contrato"},
    "inicio": {"inicio", "início", "data inicio", "data início", "inicio contrato", "início contrato"},
    "fim": {"fim", "data fim", "termino", "término", "final", "data termino", "data término"},
    "tce": {"tce", "contrato", "numero contrato", "num contrato", "n contrato"},
}

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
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
    comparison_mode_label: str,
    selected_status_label: str,
    limit_label: str,
) -> None:
    history = load_history()
    history.insert(
        0,
        {
            "export_id": export_id,
            "created_at": datetime.now().strftime("%d/%m/%Y %H:%M"),
            "total_count": total_count,
            "exceeded_count": exceeded_count,
            "within_count": within_count,
            "comparison_mode": comparison_mode_label,
            "selected_status": selected_status_label,
            "detail_export_available": exceeded_count > 0,
            "within_detail_export_available": within_count > 0,
            "limit_label": limit_label,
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
        "core_fields": CORE_FIELDS,
        "optional_fields": OPTIONAL_FIELDS,
        "analysis_report": [],
        "status_values": [],
        "selected_status_label": "Todos",
        "selected_status": None,
        "today_iso": date.today().isoformat(),
        "limit_years": DEFAULT_LIMIT_YEARS,
        "limit_label": "2 anos",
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


def enrich_result_search_data(payload: dict) -> dict:
    tces_by_cpf: dict[str, set[str]] = {}
    for details_key in DETAIL_GROUPS.values():
        for person in payload.get(details_key, []):
            cpf = str(person.get("cpf", ""))
            if not cpf:
                continue
            tces_by_cpf.setdefault(cpf, set()).update(
                str(contract.get("tce", "")).strip()
                for contract in person.get("contratos", [])
                if str(contract.get("tce", "")).strip()
            )

    for row in payload.get("result", []):
        if not row.get("tces"):
            row["tces"] = " ".join(sorted(tces_by_cpf.get(str(row.get("cpf", "")), set())))
    return payload


def selected_statuses_from_form(form) -> list[str]:
    selected = [status for status in form.getlist("status_filter") if status]
    if not selected or "__all__" in selected:
        return []
    return selected


def format_status_selection(selected_statuses: list[str]) -> str:
    return "Todos" if not selected_statuses else ", ".join(selected_statuses)


def format_date(value: object) -> str:
    if pd.isna(value):
        return ""
    return pd.Timestamp(value).strftime("%d/%m/%Y")


def comparison_settings_from_form(form) -> tuple[str, pd.Timestamp, str]:
    mode = form.get("comparison_date_mode", "today")
    if mode not in {"today", "final_date", "active_end_date"}:
        mode = "today"

    today = pd.Timestamp(date.today())
    if mode == "today":
        return mode, today, f"Somente até hoje ({format_date(today)})"
    if mode == "final_date":
        return mode, today, "Data final da planilha"

    raw_date = str(form.get("active_end_date", "")).strip()
    reference_date = pd.to_datetime(raw_date, format="%Y-%m-%d", errors="coerce")
    if pd.isna(reference_date):
        raise ValueError("Informe uma data válida para o encerramento dos contratos ativos.")
    reference_date = pd.Timestamp(reference_date).normalize()
    return mode, reference_date, f"Contratos ativos até {format_date(reference_date)}"


def parse_limit_years(value: object) -> float:
    text = str(value or "").strip().replace(",", ".")
    try:
        limit = float(text)
    except ValueError:
        return DEFAULT_LIMIT_YEARS
    if limit <= 0:
        return DEFAULT_LIMIT_YEARS
    return min(limit, 50)


def format_limit_label(limit_years: float) -> str:
    if float(limit_years).is_integer():
        value = str(int(limit_years))
    else:
        value = f"{limit_years:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    unit = "ano" if value == "1" else "anos"
    return f"{value} {unit}"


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
                "core_mapping_complete": all(field in mapping for field in CORE_FIELDS),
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
    comparison_date_mode, reference_date, _ = comparison_settings_from_form(form)

    for index in range(file_count):
        saved_name = form.get(f"file_{index}_saved", "")
        original_name = form.get(f"file_{index}_original", saved_name)
        path = uploaded_path(saved_name)
        frame = read_spreadsheet(path)
        frame.columns = [str(column).strip() for column in frame.columns]

        mapping = {field: form.get(f"file_{index}_{field}", "") for field in FIELDS}
        missing = [FIELD_LABELS[field] for field in CORE_FIELDS if mapping.get(field) not in frame.columns]
        if missing:
            raise ValueError(f"Mapeamento incompleto em {original_name}: {', '.join(missing)}.")

        selected = frame[[mapping[field] for field in CORE_FIELDS]].copy()
        selected.columns = CORE_FIELDS
        for field in OPTIONAL_FIELDS:
            column = mapping.get(field)
            selected[field] = frame[column] if column in frame.columns else ""
        selected["arquivo_origem"] = original_name
        selected["linha_origem"] = selected.index + 2
        frames.append(selected)

    if not frames:
        raise ValueError("Nenhum arquivo foi informado para comparação.")

    contracts = pd.concat(frames, ignore_index=True)
    linhas_lidas = len(contracts)
    contracts["cpf"] = contracts["cpf"].apply(normalize_cpf)
    contracts["nome"] = contracts["nome"].fillna("").astype(str).str.strip()
    contracts["status"] = contracts["status"].fillna("").astype(str).str.strip()
    contracts["tce"] = contracts["tce"].fillna("").astype(str).str.strip()
    contracts["inicio"] = pd.to_datetime(contracts["inicio"], dayfirst=True, errors="coerce")
    contracts["fim"] = pd.to_datetime(contracts["fim"], dayfirst=True, errors="coerce")

    empty_cpf = contracts["cpf"].eq("")
    invalid_start = contracts["inicio"].isna()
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

    contracts["fim_calculado"] = contracts["fim"].fillna(reference_date)
    if comparison_date_mode in {"today", "active_end_date"}:
        contracts["fim_calculado"] = contracts["fim_calculado"].clip(upper=reference_date)
    contracts.loc[inverted_dates, "fim_calculado"] = contracts.loc[inverted_dates, "inicio"] - pd.Timedelta(days=1)
    descartadas_invalidas = int((empty_cpf | invalid_start).sum())
    contracts = contracts[contracts["cpf"].ne("") & contracts["inicio"].notna()].copy()

    if contracts.empty:
        raise ValueError("Nenhum registro válido foi encontrado. Confira CPF e data de início.")

    removidas_status = 0
    selected_statuses = selected_statuses_from_form(form)
    if selected_statuses:
        before_filter = len(contracts)
        contracts = contracts[contracts["status"].isin(selected_statuses)].copy()
        removidas_status = before_filter - len(contracts)
        selected_status_label = format_status_selection(selected_statuses)
        report.append(
            {
                "type": "info",
                "message": f"Filtro de status aplicado: {selected_status_label}. {before_filter - len(contracts)} registro(s) ficaram fora da comparação.",
            }
        )
        if contracts.empty:
            raise ValueError(
                "Nenhum registro restou após aplicar o filtro de Status. "
                "Verifique se a coluna de Status mapeada corresponde aos status selecionados."
            )

    missing_end = int(contracts["fim"].isna().sum())
    if missing_end:
        report.append(
            {
                "type": "warning",
                "message": f"{missing_end} registro(s) sem data final válida foram calculados pela data de referência escolhida.",
            }
        )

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

    stats = {
        "linhas_lidas": linhas_lidas,
        "descartadas_invalidas": descartadas_invalidas,
        "removidas_status": int(removidas_status),
        "contratos_considerados": len(contracts),
        "servidores": int(contracts["cpf"].nunique()),
    }
    return contracts, report, stats


def merged_intervals(group: pd.DataFrame) -> list[list[pd.Timestamp]]:
    intervals = (
        group[["inicio", "fim_calculado"]]
        .sort_values(["inicio", "fim_calculado"])
        .itertuples(index=False, name=None)
    )
    merged: list[list[pd.Timestamp]] = []
    for start, end in intervals:
        if end < start:
            continue
        if not merged or start > merged[-1][1] + pd.Timedelta(days=1):
            merged.append([start, end])
        elif end > merged[-1][1]:
            merged[-1][1] = end
    return merged


def summarize_contracts(contracts: pd.DataFrame) -> pd.DataFrame:
    rows = []

    for cpf, group in contracts.groupby("cpf"):
        merged = merged_intervals(group)
        total_days = sum((end - start).days + 1 for start, end in merged)
        latest = group.sort_values(["fim_calculado", "inicio"]).iloc[-1]
        first_start = min(start for start, _ in merged) if merged else group["inicio"].min()
        last_end = max(end for _, end in merged) if merged else group["inicio"].min()
        rows.append(
            {
                "cpf": cpf,
                "nome": latest["nome"],
                "status_atual": latest["status"],
                "primeiro_inicio": first_start,
                "ultimo_fim": last_end,
                "total_dias": total_days,
                "qtd_contratos": len(group),
                "tces": " ".join(sorted({str(tce).strip() for tce in group["tce"] if str(tce).strip()})),
                "arquivos": ", ".join(sorted(set(group["arquivo_origem"]))),
            }
        )

    return pd.DataFrame(rows)


def build_person_details(contracts: pd.DataFrame, subset: pd.DataFrame) -> list[dict]:
    details = []

    for _, summary in subset.iterrows():
        group = contracts[contracts["cpf"] == summary["cpf"]].sort_values(["inicio", "fim_calculado", "tce"])
        periods = [
            {
                "inicio": format_date(start),
                "fim": format_date(end),
                "dias": int((end - start).days + 1),
            }
            for start, end in merged_intervals(group)
        ]
        records = []
        for _, row in group.iterrows():
            records.append(
                {
                    "tce": row["tce"] or "Sem TCE",
                    "status": row["status"],
                    "inicio": format_date(row["inicio"]),
                    "fim_planilha": format_date(row["fim"]),
                    "fim_considerado": format_date(row["fim_calculado"]),
                    "dias": int(row["dias_contrato"]),
                    "arquivo_origem": row["arquivo_origem"],
                    "linha_origem": int(row["linha_origem"]),
                }
            )

        details.append(
            {
                "cpf": summary["cpf"],
                "nome": summary["nome"],
                "status_atual": summary["status_atual"],
                "qtd_contratos": int(summary["qtd_contratos"]),
                "total_dias": int(summary["total_dias"]),
                "total_anos": float(summary["total_anos"]),
                "dias_excedentes": int(summary["dias_excedentes"]),
                "primeiro_inicio": summary["primeiro_inicio"],
                "ultimo_fim": summary["ultimo_fim"],
                "periodos": periods,
                "contratos": records,
            }
        )

    return details


def build_exceeded_details(contracts: pd.DataFrame, result: pd.DataFrame) -> list[dict]:
    return build_person_details(contracts, result[result["dias_excedentes"] > 0].copy())


def build_within_details(contracts: pd.DataFrame, result: pd.DataFrame) -> list[dict]:
    return build_person_details(contracts, result[result["dias_excedentes"] <= 0].copy())


def detail_status_values(details: list[dict]) -> list[str]:
    return sorted(
        {
            contract["status"]
            for person in details
            for contract in person.get("contratos", [])
            if contract.get("status")
        }
    )


def selected_detail_statuses_from_request() -> list[str]:
    selected = [status for status in request.args.getlist("detail_status") if status]
    if not selected or "__all__" in selected:
        return []
    return selected


def filter_details_by_contract_statuses(details: list[dict], statuses: list[str]) -> list[dict]:
    if not statuses:
        return details
    selected = set(statuses)
    return [
        person
        for person in details
        if any(contract.get("status") in selected for contract in person.get("contratos", []))
    ]


def flatten_exceeded_details(details: list[dict]) -> pd.DataFrame:
    columns = [
        "cpf",
        "nome",
        "status_atual",
        "qtd_contratos_servidor",
        "total_dias_servidor",
        "total_anos_servidor",
        "dias_excedentes",
        "periodos_consolidados",
        "tce",
        "status_contrato",
        "inicio",
        "fim_planilha",
        "fim_considerado",
        "dias_contrato",
        "arquivo_origem",
        "linha_origem",
    ]
    rows = []
    for person in details:
        consolidated_periods = "; ".join(
            f"{period['inicio']} a {period['fim']} ({period['dias']} dias)"
            for period in person["periodos"]
        )
        for contract in person["contratos"]:
            rows.append(
                {
                    "cpf": person["cpf"],
                    "nome": person["nome"],
                    "status_atual": person["status_atual"],
                    "qtd_contratos_servidor": person["qtd_contratos"],
                    "total_dias_servidor": person["total_dias"],
                    "total_anos_servidor": person["total_anos"],
                    "dias_excedentes": person["dias_excedentes"],
                    "periodos_consolidados": consolidated_periods,
                    "tce": contract["tce"],
                    "status_contrato": contract["status"],
                    "inicio": contract["inicio"],
                    "fim_planilha": contract["fim_planilha"],
                    "fim_considerado": contract["fim_considerado"],
                    "dias_contrato": contract["dias"],
                    "arquivo_origem": contract["arquivo_origem"],
                    "linha_origem": contract["linha_origem"],
                }
            )

    return pd.DataFrame(rows, columns=columns)


def detail_summary_frame(details: list[dict]) -> pd.DataFrame:
    columns = [
        "cpf",
        "nome",
        "status_atual",
        "primeiro_inicio",
        "ultimo_fim",
        "qtd_contratos",
        "total_dias",
        "total_anos",
        "dias_excedentes",
    ]
    return pd.DataFrame(
        [
            {
                "cpf": person["cpf"],
                "nome": person["nome"],
                "status_atual": person["status_atual"],
                "primeiro_inicio": person["primeiro_inicio"],
                "ultimo_fim": person["ultimo_fim"],
                "qtd_contratos": person["qtd_contratos"],
                "total_dias": person["total_dias"],
                "total_anos": person["total_anos"],
                "dias_excedentes": person["dias_excedentes"],
            }
            for person in details
        ],
        columns=columns,
    )


def detail_periods_frame(details: list[dict]) -> pd.DataFrame:
    columns = ["cpf", "nome", "inicio_periodo", "fim_periodo", "dias_periodo"]
    rows = []
    for person in details:
        for period in person["periodos"]:
            rows.append(
                {
                    "cpf": person["cpf"],
                    "nome": person["nome"],
                    "inicio_periodo": period["inicio"],
                    "fim_periodo": period["fim"],
                    "dias_periodo": period["dias"],
                }
            )
    return pd.DataFrame(rows, columns=columns)


def compare_contracts(contracts: pd.DataFrame, limit_years: float = 2) -> pd.DataFrame:
    limit_days = round(limit_years * DAYS_PER_YEAR)
    limit_label = format_limit_label(limit_years)
    grouped = summarize_contracts(contracts).sort_values(["total_dias", "nome"], ascending=[False, True])
    grouped["total_anos"] = (grouped["total_dias"] / DAYS_PER_YEAR).round(2)
    grouped["dias_excedentes"] = (grouped["total_dias"] - limit_days).clip(lower=0).astype(int)
    grouped["ultrapassou_limite"] = grouped["dias_excedentes"] > 0
    grouped["primeiro_inicio"] = grouped["primeiro_inicio"].dt.strftime("%d/%m/%Y")
    grouped["ultimo_fim"] = grouped["ultimo_fim"].dt.strftime("%d/%m/%Y")
    grouped["resultado"] = grouped["ultrapassou_limite"].map(
        {True: f"Ultrapassou {limit_label}", False: "Dentro do limite"}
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
            "tces",
            "arquivos",
        ]
    ]


def filtered_result(result: pd.DataFrame, group: str) -> pd.DataFrame:
    if group == "excedidos":
        data = result[result["dias_excedentes"] > 0].copy()
    elif group == "dentro":
        data = result[result["dias_excedentes"] <= 0].copy()
    else:
        data = result.copy()
    return data.drop(columns=RESULT_EXPORT_INTERNAL_COLUMNS, errors="ignore")


def style_excel_worksheet(worksheet, widths: dict[str, int] | None = None) -> None:
    header_fill = PatternFill("solid", fgColor="1F2937")
    header_font = Font(color="FFFFFF", bold=True)
    worksheet.freeze_panes = "A2"
    for cell in worksheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=False)

    for column_cells in worksheet.columns:
        header = str(column_cells[0].value or "")
        max_length = max(len(str(cell.value or "")) for cell in column_cells)
        width = widths.get(header, min(max_length + 2, 38)) if widths else min(max_length + 2, 45)
        worksheet.column_dimensions[column_cells[0].column_letter].width = width
        for cell in column_cells[1:]:
            cell.alignment = Alignment(vertical="top", wrap_text=False, shrink_to_fit=False)


def save_excel(data: pd.DataFrame, export_id: str, group: str) -> Path:
    path = EXPORT_DIR / f"comparacao_{group}_{export_id}.xlsx"
    sheet_name = EXPORT_GROUPS[group]["sheet"]
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        data.to_excel(writer, index=False, sheet_name=sheet_name)
        worksheet = writer.sheets[sheet_name]
        style_excel_worksheet(worksheet)
    return path


def save_detail_excel(details: list[dict], export_id: str, suffix: str = "", group: str = "detalhes_excedidos") -> Path:
    path = EXPORT_DIR / f"comparacao_{group}{suffix}_{export_id}.xlsx"
    summary = detail_summary_frame(details)
    periods = detail_periods_frame(details)
    contracts = flatten_exceeded_details(details).drop(columns=["periodos_consolidados"], errors="ignore")

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        summary.to_excel(writer, index=False, sheet_name="Resumo")
        periods.to_excel(writer, index=False, sheet_name="Periodos")
        contracts.to_excel(writer, index=False, sheet_name="Contratos")

        style_excel_worksheet(
            writer.sheets["Resumo"],
            {
                "cpf": 16,
                "nome": 34,
                "status_atual": 20,
                "primeiro_inicio": 16,
                "ultimo_fim": 16,
                "qtd_contratos": 15,
                "total_dias": 13,
                "total_anos": 13,
                "dias_excedentes": 16,
            },
        )
        style_excel_worksheet(
            writer.sheets["Periodos"],
            {
                "cpf": 16,
                "nome": 34,
                "inicio_periodo": 16,
                "fim_periodo": 16,
                "dias_periodo": 14,
            },
        )
        style_excel_worksheet(
            writer.sheets["Contratos"],
            {
                "cpf": 16,
                "nome": 34,
                "status_atual": 18,
                "qtd_contratos_servidor": 20,
                "total_dias_servidor": 18,
                "total_anos_servidor": 18,
                "dias_excedentes": 16,
                "tce": 24,
                "status_contrato": 20,
                "inicio": 14,
                "fim_planilha": 16,
                "fim_considerado": 17,
                "dias_contrato": 15,
                "arquivo_origem": 36,
                "linha_origem": 13,
            },
        )
    return path


def pdf_text(value: object, chunk_size: int = 22) -> str:
    words = ("" if value is None else str(value)).split(" ")
    wrapped = []
    for word in words:
        if len(word) <= chunk_size:
            wrapped.append(word)
            continue
        wrapped.append(" ".join(word[index : index + chunk_size] for index in range(0, len(word), chunk_size)))
    return " ".join(wrapped)


def pdf_cell(value: object, style) -> Paragraph:
    return Paragraph(escape(pdf_text(value)), style)


def build_pdf_table(data: list[list], widths: list[int], header_rows: int = 1) -> Table:
    table = Table(data, colWidths=widths, repeatRows=header_rows)
    table.hAlign = "LEFT"
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, header_rows - 1), colors.HexColor("#1f2937")),
                ("TEXTCOLOR", (0, 0), (-1, header_rows - 1), colors.white),
                ("FONTNAME", (0, 0), (-1, header_rows - 1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.4),
                ("LEADING", (0, 0), (-1, -1), 8.5),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#d1d5db")),
                ("ROWBACKGROUNDS", (0, header_rows), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return table


def save_detail_pdf(details: list[dict], export_id: str, suffix: str = "", group: str = "detalhes_excedidos") -> Path:
    path = EXPORT_DIR / f"comparacao_{group}{suffix}_{export_id}.pdf"
    doc = SimpleDocTemplate(
        str(path),
        pagesize=landscape(A4),
        rightMargin=18,
        leftMargin=18,
        topMargin=18,
        bottomMargin=18,
    )
    styles = getSampleStyleSheet()
    normal = ParagraphStyle(
        "DetailCell",
        parent=styles["Normal"],
        fontSize=7.2,
        leading=8.2,
        spaceAfter=0,
    )
    person_title = ParagraphStyle(
        "PersonTitle",
        parent=styles["Heading3"],
        fontSize=10.5,
        leading=12,
        textColor=colors.HexColor("#111827"),
        spaceBefore=2,
        spaceAfter=3,
    )
    meta_style = ParagraphStyle(
        "DetailMeta",
        parent=styles["Normal"],
        fontSize=7.5,
        leading=9,
        textColor=colors.HexColor("#374151"),
        spaceAfter=3,
    )
    periods_style = ParagraphStyle(
        "DetailPeriods",
        parent=styles["Normal"],
        fontSize=7.2,
        leading=8.6,
        textColor=colors.HexColor("#4b5563"),
        leftIndent=0,
        spaceAfter=5,
    )
    story = [
        Paragraph(EXPORT_GROUPS[group]["title"], styles["Title"]),
        Paragraph(f"Gerado em {datetime.now().strftime('%d/%m/%Y %H:%M')}", styles["Normal"]),
        Spacer(1, 10),
    ]

    if not details:
        story.append(Paragraph("Nenhum servidor foi encontrado para detalhamento.", styles["Normal"]))
        doc.build(story)
        return path

    for index, person in enumerate(details):
        if index:
            story.append(Spacer(1, 12))
        title = f"{person['nome']} - CPF {person['cpf']}"
        situacao = (
            f"{person['dias_excedentes']} dias excedentes"
            if person["dias_excedentes"] > 0
            else "dentro do limite"
        )
        subtitle = (
            f"Status: {person['status_atual']} | "
            f"{person['qtd_contratos']} contrato(s) | "
            f"{person['total_dias']} dias totais | "
            f"{situacao}"
        )
        periods_text = "; ".join(
            f"{period['inicio']} a {period['fim']} ({period['dias']} dias)" for period in person["periodos"]
        )
        if not periods_text:
            periods_text = "Nenhum período consolidado válido."

        story.append(Paragraph(escape(title), person_title))
        story.append(Paragraph(escape(subtitle), meta_style))
        story.append(Paragraph(f"<b>Períodos considerados:</b> {escape(periods_text)}", periods_style))

        contract_rows = [["TCE", "Status", "Inicio", "Fim planilha", "Fim considerado", "Dias", "Origem"]]
        for contract in person["contratos"]:
            origin = f"{contract['arquivo_origem']} linha {contract['linha_origem']}"
            contract_rows.append(
                [
                    pdf_cell(contract["tce"], normal),
                    pdf_cell(contract["status"], normal),
                    contract["inicio"],
                    contract["fim_planilha"] or "-",
                    contract["fim_considerado"],
                    contract["dias"],
                    pdf_cell(origin, normal),
                ]
            )
        story.append(build_pdf_table(contract_rows, [74, 92, 62, 72, 82, 38, 386]))

    doc.build(story)
    return path


def save_pdf(data: pd.DataFrame, export_id: str, group: str) -> Path:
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
    cell_style = ParagraphStyle(
        "GeneralCell",
        parent=styles["Normal"],
        fontSize=8,
        leading=9.5,
        spaceAfter=0,
    )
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
    headers = [
        "CPF",
        "Nome",
        "Status",
        "Inicio",
        "Fim",
        "Contratos",
        "Dias",
        "Anos",
        "Excedente",
        "Resultado",
    ]
    widths = [80, 196, 92, 62, 62, 56, 48, 46, 60, 102]

    frame = data.reindex(columns=pdf_columns).fillna("")
    if frame.empty:
        story.append(Paragraph("Nenhum registro para este grupo.", styles["Normal"]))
    else:
        table_data = [headers]
        for _, row in frame.iterrows():
            table_data.append([pdf_cell(row[column], cell_style) for column in pdf_columns])
        story.append(build_pdf_table(table_data, widths))

    doc.build(story)
    return path


def save_exports(
    result: pd.DataFrame,
    exceeded_details: list[dict],
    within_details: list[dict],
    export_id: str,
) -> None:
    detail_sources = {
        "detalhes_excedidos": exceeded_details,
        "detalhes_dentro": within_details,
    }
    for group in EXPORT_GROUPS:
        if group in detail_sources:
            details = detail_sources[group]
            save_detail_excel(details, export_id, group=group)
            save_detail_pdf(details, export_id, group=group)
            continue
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
        limit_years = parse_limit_years(request.form.get("limit_years", DEFAULT_LIMIT_YEARS))
        limit_label = format_limit_label(limit_years)
        return render_template(
            "review.html",
            **base_context(
                active_page="upload",
                files=files,
                status_values=status_values,
                limit_years=limit_years,
                limit_label=limit_label,
            ),
        )
    except Exception as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))


@app.route("/compare", methods=["POST"])
def compare():
    try:
        _, _, comparison_mode_label = comparison_settings_from_form(request.form)
        limit_years = parse_limit_years(request.form.get("limit_years", DEFAULT_LIMIT_YEARS))
        limit_label = format_limit_label(limit_years)
        contracts, analysis_report, stats = prepare_contracts_from_mapping(request.form)
        result = compare_contracts(contracts, limit_years)
        exceeded_details = build_exceeded_details(contracts, result)
        within_details = build_within_details(contracts, result)
        export_id = uuid4().hex
        exceeded_count = int((result["dias_excedentes"] > 0).sum())
        within_count = int((result["dias_excedentes"] <= 0).sum())
        save_exports(result, exceeded_details, within_details, export_id)
        selected_statuses = selected_statuses_from_form(request.form)
        selected_status_label = format_status_selection(selected_statuses)
        add_history_entry(
            export_id,
            len(result),
            exceeded_count,
            within_count,
            comparison_mode_label,
            selected_status_label,
            limit_label,
        )
        save_result_payload(
            export_id,
            {
                "result": json.loads(result.to_json(orient="records", force_ascii=False)),
                "exceeded_details": exceeded_details,
                "within_details": within_details,
                "export_id": export_id,
                "exceeded_count": exceeded_count,
                "within_count": within_count,
                "total_count": len(result),
                "comparison_mode_label": comparison_mode_label,
                "analysis_report": analysis_report,
                "selected_status_label": selected_status_label,
                "created_at": datetime.now().strftime("%d/%m/%Y %H:%M"),
                "limit_years": limit_years,
                "limit_label": limit_label,
                "stats": stats,
                "limit_days": round(limit_years * DAYS_PER_YEAR),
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
    payload = enrich_result_search_data(payload)
    return render_template("result.html", **base_context(active_page="result", **payload))


@app.route("/resultado/<export_id>/excedidos")
def exceeded_details_page(export_id: str):
    payload = load_result_payload(export_id)
    if payload is None:
        flash("Resultado não encontrado. Gere uma nova comparação.", "error")
        return redirect(url_for("index"))
    if payload.get("exceeded_count") and not payload.get("exceeded_details"):
        flash("Este resultado foi gerado antes do detalhamento por TCE. Gere uma nova comparação para ver os contratos excedidos.", "error")
        return redirect(url_for("result_page", export_id=export_id))
    return render_template(
        "exceeded_details.html",
        **base_context(
            active_page="details",
            detail_status_values=detail_status_values(payload.get("exceeded_details", [])),
            **payload,
        ),
    )


@app.route("/resultado/<export_id>/dentro")
def within_details_page(export_id: str):
    payload = load_result_payload(export_id)
    if payload is None:
        flash("Resultado não encontrado. Gere uma nova comparação.", "error")
        return redirect(url_for("index"))
    if payload.get("within_count") and "within_details" not in payload:
        flash("Este resultado foi gerado antes do detalhamento dos contratos dentro do prazo. Gere uma nova comparação para visualizá-los.", "error")
        return redirect(url_for("result_page", export_id=export_id))
    return render_template(
        "within_details.html",
        **base_context(
            active_page="within",
            detail_status_values=detail_status_values(payload.get("within_details", [])),
            **payload,
        ),
    )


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


def download_filtered_details(export_id: str, kind: str, statuses: list[str], group: str = "detalhes_excedidos"):
    payload = load_result_payload(export_id)
    if payload is None:
        flash("Resultado não encontrado. Gere uma nova comparação.", "error")
        return redirect(url_for("index"))

    extension = "xlsx" if kind == "excel" else "pdf" if kind == "pdf" else None
    if extension is None:
        flash("Tipo de exportação inválido.", "error")
        return redirect(url_for("result_page", export_id=export_id))

    details_key = DETAIL_GROUPS[group]
    back_route = "within_details_page" if group == "detalhes_dentro" else "exceeded_details_page"
    details = filter_details_by_contract_statuses(payload.get(details_key, []), statuses)
    if not details:
        flash("Nenhum contrato encontrado para os status escolhidos.", "error")
        return redirect(url_for(back_route, export_id=export_id))

    if statuses:
        suffix_text = "_".join(normalize_text(status).replace(" ", "_") for status in statuses)
        suffix = f"_{suffix_text[:80]}"
    else:
        suffix = ""
    path = (
        save_detail_excel(details, export_id, suffix, group)
        if extension == "xlsx"
        else save_detail_pdf(details, export_id, suffix, group)
    )
    return send_file(path, as_attachment=True, download_name=path.name)


@app.route("/download-selected")
def download_selected():
    export_id = request.args.get("export_id", "")
    group = request.args.get("group", "")
    kind = request.args.get("kind", "")
    if group in DETAIL_GROUPS:
        detail_statuses = selected_detail_statuses_from_request()
        if detail_statuses:
            return download_filtered_details(export_id, kind, detail_statuses, group)
    return download(export_id, group, kind)


if __name__ == "__main__":
    UPLOAD_DIR.mkdir(exist_ok=True)
    EXPORT_DIR.mkdir(exist_ok=True)
    debug_enabled = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_enabled, port=int(os.environ.get("PORT", "5000")))

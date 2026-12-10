import io
from typing import Dict, Any, List
import pandas as pd
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate,
    Table,
    TableStyle,
    Paragraph,
    Spacer,
)
from reportlab.lib.styles import ParagraphStyle
from .base_generator import BasePDFGenerator


def _fmt_hours_arg(val: float) -> str:
    """Formatea horas en estilo argentino (sin decimales si es entero, o con coma decimal)."""
    if abs(val - round(val)) < 1e-6:
        return f"{int(round(val)):,}".replace(",", ".")
    return f"{val:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_money_arg(val: float, symbol: str = "USD") -> str:
    """Formatea importes en estilo argentino: USD 82.194,00."""
    formatted = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{symbol} {formatted}"


class HorasConsolidadasPDFGenerator(BasePDFGenerator):
    """
    Generador especializado para certificados de Pool de Horas Consolidadas
    con celdas combinadas verticalmente (SPAN) para Horas Contratadas,
    Horas Extras, Valor Hora Extra, Tarifa Base, Tarifa Extras y Total.
    """

    HEADER_BLUE = colors.HexColor("#2B6CB0")
    HIGHLIGHT_BLUE = colors.HexColor("#D9E2F3")

    def build_pdf(
        self,
        buffer: io.BytesIO,
        metadata: Dict[str, Any],
        df_data: pd.DataFrame,
        options: Dict[str, Any],
    ) -> bytes:
        from utils.excel_handler import parse_arg_number

        doc = SimpleDocTemplate(
            buffer,
            pagesize=self.page_size,
            leftMargin=self.margin + 12,
            rightMargin=self.margin + 12,
            topMargin=self.margin + 12,
            bottomMargin=self.margin + 12,
        )

        story = []
        available_width = self.content_width - 24

        # 1. ENCABEZADO CORPORATIVO (Izquierda: datos certificado | Derecha: Sullair)
        style_title = ParagraphStyle(
            "TitlePool",
            parent=self.styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=12,
        )
        style_meta = ParagraphStyle(
            "MetaPool",
            parent=self.styles["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
        )
        style_sucursal_bold = ParagraphStyle(
            "SucBoldPool",
            parent=self.styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9,
            leading=12,
            alignment=2,
        )
        style_sucursal = ParagraphStyle(
            "SucPool",
            parent=self.styles["Normal"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=11.5,
            alignment=2,
        )

        cert_nro = str(metadata.get("certificado_nro", "1"))
        cliente = str(metadata.get("cliente", ""))
        servicio = str(metadata.get("servicio", ""))
        periodo = str(metadata.get("periodo", ""))
        oc_np = str(metadata.get("oc_np", ""))
        moneda = str(metadata.get("moneda", "USD")).strip() or "USD"

        meta_rows = [
            [Paragraph("CERTIFICACIÓN DE SERVICIOS — POOL DE HORAS", style_title), Paragraph("", style_meta)],
            [Spacer(1, 4), Spacer(1, 4)],
            [Paragraph("<b>Certificado N°</b>", style_meta), Paragraph(f"&nbsp;&nbsp;{cert_nro}", style_meta)],
            [
                Paragraph("<b>Cliente</b>", style_meta),
                Paragraph(
                    f"&nbsp;&nbsp;{cliente}"
                    + (f"&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;<b>Servicio / Obra:</b>&nbsp;{servicio}" if servicio else ""),
                    style_meta,
                ),
            ],
        ]
        if periodo or oc_np:
            extra_line = []
            if periodo:
                extra_line.append(f"<b>Período:</b>&nbsp;{periodo}")
            if oc_np:
                extra_line.append(f"<b>OC / NP N°:</b>&nbsp;{oc_np}")
            meta_rows.append(
                [Paragraph("<b>Referencia</b>", style_meta), Paragraph("&nbsp;&nbsp;" + "&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;".join(extra_line), style_meta)]
            )

        t_meta_left = Table(meta_rows, colWidths=[110, max(260, available_width - 370)])
        t_meta_left.setStyle(
            TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ])
        )

        sucursal = str(metadata.get("sucursal", "Sucursal NQN y Valle"))
        direccion = str(metadata.get("direccion", "Industriales Neuquinos 2920, PIN"))
        telefono = str(metadata.get("telefono", "T:[0299] 4782500"))
        t_sucursal_right = Table(
            [
                [Paragraph("SULLAIR ARGENTINA SA", style_sucursal_bold)],
                [Paragraph(sucursal, style_sucursal)],
                [Paragraph(direccion, style_sucursal)],
                [Paragraph(telefono, style_sucursal)],
            ],
            colWidths=[240],
        )
        t_sucursal_right.setStyle(
            TableStyle([
                ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
            ])
        )

        header_table = Table([[t_meta_left, t_sucursal_right]], colWidths=[available_width - 250, 250])
        header_table.setStyle(
            TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ])
        )
        story.append(header_table)
        story.append(Spacer(1, 14))

        # 2. TABLA CONSOLIDADA DE HORAS CON CELDAS COMBINADAS (SPAN)
        style_hdr = ParagraphStyle(
            "PoolHdr",
            parent=self.styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=10.5,
            alignment=1,
            textColor=colors.white,
        )
        style_cell = ParagraphStyle(
            "PoolCell",
            parent=self.styles["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=11,
            alignment=1,
            textColor=colors.black,
        )
        style_cell_bold = ParagraphStyle(
            "PoolCellBold",
            parent=self.styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9,
            leading=11,
            alignment=1,
            textColor=colors.black,
        )

        headers = [
            "Serie",
            "Interno",
            "Horas de uso\nregistradas",
            "Horas de uso\ncontratadas",
            "Horas\nExtras",
            "Valor Hora\nExtra",
            "Tarifa Base",
            "Tarifa Extras",
            "Total",
        ]
        table_data: List[List[Any]] = [[Paragraph(h.replace("\n", "<br/>"), style_hdr) for h in headers]]

        # Pesos relativos fieles a la imagen de referencia
        ratios = [0.85, 0.95, 1.15, 1.15, 0.85, 1.15, 1.35, 1.25, 1.30]
        total_ratio = sum(ratios)
        col_widths = [available_width * (r / total_ratio) for r in ratios]

        # Normalizar columnas del DataFrame
        def _get_val(row_dict: dict, candidates: List[str], default: Any = "") -> Any:
            for cand in candidates:
                for k, v in row_dict.items():
                    if str(k).strip().upper() == cand.upper():
                        if v is not None and not (isinstance(v, float) and pd.isna(v)) and str(v).strip() != "":
                            return v
            return default

        # Agrupar filas por columna opcional GRUPO (si no existe o está vacía, todo es 1 solo pool)
        grouped_rows: Dict[str, List[dict]] = {}
        if df_data is not None and not df_data.empty:
            for _, row in df_data.iterrows():
                rd = row.to_dict()
                serie = str(_get_val(rd, ["SERIE", "NRO SERIE", "N° SERIE"], "")).strip()
                interno = str(_get_val(rd, ["INTERNO", "EQUIPO", "NRO INTERNO"], "")).strip()
                hrs_reg = parse_arg_number(_get_val(rd, ["HORAS DE USO REGISTRADAS", "HORAS REGISTRADAS", "HORAS", "HS REGISTRADAS"], 0))
                if not serie and not interno and hrs_reg == 0:
                    continue
                grp = str(_get_val(rd, ["GRUPO", "POOL", "CONSOLIDADO"], "DEFAULT")).strip() or "DEFAULT"
                grouped_rows.setdefault(grp, []).append(rd)

        default_hrs_contr = parse_arg_number(metadata.get("horas_contratadas", 460))
        default_val_extra = parse_arg_number(metadata.get("valor_hora_extra", 133))
        default_tarifa_base = parse_arg_number(metadata.get("tarifa_base", 61180))

        table_style_cmds = [
            ("BACKGROUND", (0, 0), (-1, 0), self.HEADER_BLUE),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.85, colors.black),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("TOPPADDING", (0, 0), (-1, 0), 7),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 7),
            ("TOPPADDING", (0, 1), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 1), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]

        grand_total = 0.0
        current_row_idx = 1

        if not grouped_rows:
            table_data.append([Paragraph("-", style_cell) for _ in headers])
        else:
            for grp_name, rows in grouped_rows.items():
                start_row = current_row_idx
                end_row = start_row + len(rows) - 1

                # Sumar horas registradas del grupo
                sum_hrs_reg = sum(
                    parse_arg_number(_get_val(r, ["HORAS DE USO REGISTRADAS", "HORAS REGISTRADAS", "HORAS", "HS REGISTRADAS"], 0))
                    for r in rows
                )

                # Leer parámetros del pool desde la primera fila del grupo o fallback a metadata
                first_row = rows[0]
                raw_hc = _get_val(first_row, ["HORAS DE USO CONTRATADAS", "HORAS CONTRATADAS", "HS CONTRATADAS"], None)
                raw_vhe = _get_val(first_row, ["VALOR HORA EXTRA", "VALOR HS EXTRA", "TARIFA HORA EXTRA"], None)
                raw_tb = _get_val(first_row, ["TARIFA BASE", "MONTO BASE", "VALOR BASE"], None)

                hrs_contr = parse_arg_number(raw_hc) if raw_hc is not None else default_hrs_contr
                val_extra = parse_arg_number(raw_vhe) if raw_vhe is not None else default_val_extra
                tarifa_base = parse_arg_number(raw_tb) if raw_tb is not None else default_tarifa_base

                hrs_extra = max(0.0, round(sum_hrs_reg - hrs_contr, 4))
                tarifa_extras = round(hrs_extra * val_extra, 2)
                total_pool = round(tarifa_base + tarifa_extras, 2)
                grand_total += total_pool

                for i, r in enumerate(rows):
                    serie = str(_get_val(r, ["SERIE", "NRO SERIE", "N° SERIE"], "-")).strip()
                    interno = str(_get_val(r, ["INTERNO", "EQUIPO", "NRO INTERNO"], "-")).strip()
                    hrs_reg = parse_arg_number(_get_val(r, ["HORAS DE USO REGISTRADAS", "HORAS REGISTRADAS", "HORAS", "HS REGISTRADAS"], 0))

                    if i == 0:
                        row_cells = [
                            Paragraph(serie, style_cell),
                            Paragraph(interno, style_cell),
                            Paragraph(_fmt_hours_arg(hrs_reg), style_cell),
                            Paragraph(_fmt_hours_arg(hrs_contr), style_cell),
                            Paragraph(_fmt_hours_arg(hrs_extra), style_cell),
                            Paragraph(_fmt_money_arg(val_extra, moneda), style_cell),
                            Paragraph(_fmt_money_arg(tarifa_base, moneda), style_cell),
                            Paragraph(_fmt_money_arg(tarifa_extras, moneda), style_cell),
                            Paragraph(f"<b>{_fmt_money_arg(total_pool, moneda)}</b>", style_cell_bold),
                        ]
                    else:
                        row_cells = [
                            Paragraph(serie, style_cell),
                            Paragraph(interno, style_cell),
                            Paragraph(_fmt_hours_arg(hrs_reg), style_cell),
                            "",
                            "",
                            "",
                            "",
                            "",
                            "",
                        ]
                    table_data.append(row_cells)
                    current_row_idx += 1

                # Combinar verticalmente las columnas 3..8 cuando el grupo tiene más de 1 fila
                if end_row > start_row:
                    for col_idx in range(3, 9):
                        table_style_cmds.append(("SPAN", (col_idx, start_row), (col_idx, end_row)))

                # Resaltar en celeste suave "Horas Extras" (col 4) y "Total" (col 8)
                table_style_cmds.append(("BACKGROUND", (4, start_row), (4, end_row), self.HIGHLIGHT_BLUE))
                table_style_cmds.append(("BACKGROUND", (8, start_row), (8, end_row), self.HIGHLIGHT_BLUE))

            # Si hubo más de 1 grupo, agregar fila de Total General
            if len(grouped_rows) > 1:
                tot_row = ["" for _ in headers]
                tot_row[7] = Paragraph("<b>TOTAL GENERAL</b>", style_cell_bold)
                tot_row[8] = Paragraph(f"<b>{_fmt_money_arg(grand_total, moneda)}</b>", style_cell_bold)
                table_data.append(tot_row)
                tot_idx = current_row_idx
                table_style_cmds.append(("SPAN", (0, tot_idx), (6, tot_idx)))
                table_style_cmds.append(("BACKGROUND", (7, tot_idx), (8, tot_idx), self.HIGHLIGHT_BLUE))

        pool_table = Table(table_data, colWidths=col_widths, repeatRows=1)
        pool_table.setStyle(TableStyle(table_style_cmds))
        story.append(pool_table)
        story.append(Spacer(1, 18))

        # 3. OBSERVACIONES + FIRMA + LOGO SULLAIR
        obs_text = metadata.get("observacion", "")
        show_obs = options.get("show_observations", True)
        clean_obs = str(obs_text).strip() if obs_text and not pd.isna(obs_text) else ""
        if clean_obs.lower() in ["nan", "none", "null", "-"]:
            clean_obs = ""

        style_obs_label = ParagraphStyle("ObsLblPool", parent=self.styles["Normal"], fontName="Helvetica-Bold", fontSize=9, leading=12)
        style_obs_text = ParagraphStyle("ObsTxtPool", parent=self.styles["Normal"], fontName="Helvetica", fontSize=8.5, leading=11)

        if show_obs and clean_obs:
            obs_flowable = [
                Paragraph("<b>Observación:</b>", style_obs_label),
                Spacer(1, 4),
                Paragraph(clean_obs, style_obs_text),
            ]
        else:
            obs_flowable = Paragraph("", self.style_normal)

        signer_name = metadata.get("firmante_nombre", "Federico García Cendra")
        signer_role = metadata.get("firmante_cargo", "Comercial Alquileres")
        show_sig = options.get("show_signature", True)
        sig_source = metadata.get("firma_source") or metadata.get("firma_base64")

        sig_flowable = (
            self.get_signature_flowable(signer_name, signer_role, width=130, height=48, sig_img_source=sig_source)
            if show_sig
            else Paragraph("", self.style_normal)
        )

        logo_flowable = self.get_logo_flowable(width=135, height=30)
        if not logo_flowable:
            logo_flowable = Paragraph("<b>SULLAIR ARGENTINA</b>", self.style_cell_bold_center)

        footer_table = Table(
            [[obs_flowable, sig_flowable, logo_flowable]],
            colWidths=[available_width - 320, 160, 160],
        )
        footer_table.setStyle(
            TableStyle([
                ("VALIGN", (0, 0), (0, 0), "TOP"),
                ("VALIGN", (1, 0), (-1, -1), "BOTTOM"),
                ("ALIGN", (1, 0), (1, 0), "CENTER"),
                ("ALIGN", (2, 0), (2, 0), "RIGHT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ])
        )
        story.append(footer_table)

        trim_frame = options.get("trim_frame", True)
        if trim_frame:
            story.append(self.get_closing_box_flowable(bottom_padding=12))
            doc.build(story)
        else:
            doc.build(story, onFirstPage=self.draw_outer_frame, onLaterPages=self.draw_outer_frame)
        return buffer.getvalue()

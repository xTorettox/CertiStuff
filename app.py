import os
import io
import json
import time
import hmac
import hashlib
import urllib.parse
import urllib.request
import datetime
import streamlit as st
import pandas as pd
from PIL import Image
from sullapps_ui import (
    inject_custom_css,
    sullapps_spinner,
    celebrate_success,
    verify_sullapps_sso,
    render_sullapps_portal_notice,
    clear_sullapps_sso,
    _get_sso_secret,
)

# Configuración de página Streamlit
_CERTIFLOW_ICON = os.path.join(os.path.dirname(__file__), "assets", "logo_certiflow_mini.png")
st.set_page_config(
    page_title="CertiFlow | Generador de Certificados - Sullair Argentina",
    page_icon=_CERTIFLOW_ICON if os.path.exists(_CERTIFLOW_ICON) else "📄",
    layout="wide",
    initial_sidebar_state="expanded"
)
inject_custom_css()

# Evitar que los desplegables de la barra lateral queden recortados arriba y asegurar visibilidad cómoda
st.markdown(
    """
    <style>
    section[data-testid="stSidebar"] [data-testid="stSidebarContent"] {
        padding-top: 1.65rem !important;
    }
    [data-baseweb="popover"] ul[role="listbox"] {
        max-height: 240px !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

QUOTEFORGE_BRIDGE_URL = os.environ.get(
    "QUOTEFORGE_BRIDGE_URL",
    "https://sullapps.fedev.com.ar/apps/quoteforge/certiflow_bridge.php",
)


@st.cache_data(ttl=60, show_spinner=False)
def fetch_quoteforge_tarifarios(username: str, role: str = "user") -> dict:
    """Consulta de forma segura (HMAC-SHA256) los tarifarios de clientes y catálogo oficial desde QuoteForge."""
    secret = _get_sso_secret()
    if not secret:
        return {"ok": False, "error": "SSO_SECRET no configurado en Streamlit Secrets."}
    u = str(username or "").strip().lower()
    r = str(role or "user").strip().lower()
    ts = str(int(time.time()))
    sig = hmac.new(secret.encode("utf-8"), f"qf_bridge|{u}|{r}|{ts}".encode("utf-8"), hashlib.sha256).hexdigest()
    qs = urllib.parse.urlencode({"user": u, "role": r, "ts": ts, "sig": sig})
    url = f"{QUOTEFORGE_BRIDGE_URL}?{qs}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "CertiFlow-QuoteForge-Bridge/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            if isinstance(payload, dict):
                return payload
            return {"ok": False, "error": "Respuesta inválida de QuoteForge."}
    except Exception as ex:
        return {"ok": False, "error": f"No se pudo conectar con QuoteForge: {ex}"}

# Importar módulos del sistema
from utils.auth import check_authentication, render_user_sidebar
from utils.database import db
from utils.profile_manager import ProfileManager
from utils.excel_handler import (
    load_excel_file,
    map_excel_columns,
    parse_arg_number,
    format_arg_currency,
    get_sample_file_path,
    dataframe_to_excel_bytes,
    clean_date_val,
    auto_calculate_dataframe
)
from utils.pdf_preview import pdf_bytes_to_images, crop_pdf_to_content
from utils.bulk_handler import generate_bulk_excel_template, process_bulk_excel
from utils.signature_helper import (
    make_transparent_signature,
    pil_to_base64_data_uri,
    base64_to_pil,
    get_html5_signature_pad_html
)
from generators import get_generator_by_template

BASE_DIR = os.path.dirname(__file__)
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
CUSTOM_SIG_PATH = os.path.join(ASSETS_DIR, "firma_subida.png")
DEFAULT_SIG_PATH = os.path.join(ASSETS_DIR, "firma_default.png")
LOGO_PATH = os.path.join(ASSETS_DIR, "logo_sullair.png")

# --- CONTROL DE ACCESO UNIFICADO SULLAPPS SSO ---
sso_identity = verify_sullapps_sso()
if not sso_identity:
    render_sullapps_portal_notice(app_slug="certiflow")
    st.stop()

st.session_state["authenticated"] = True
st.session_state["username"] = sso_identity.get("username", "fcendra")
st.session_state["user_display_name"] = sso_identity.get("display_name") or st.session_state["username"]
st.session_state["user_role"] = sso_identity.get("role", "user")

# CSS personalizado para estilo corporativo de alto impacto
st.markdown("""
<style>
    .main-header {
        background: linear-gradient(135deg, #006837 0%, #004D28 100%);
        color: white;
        padding: 16px 24px;
        border-radius: 12px;
        margin-bottom: 20px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        box-shadow: 0 4px 14px rgba(0, 104, 55, 0.2);
    }
    .main-header h1 {
        color: white !important;
        font-size: 1.55rem !important;
        font-weight: 700 !important;
        margin: 0 !important;
        padding: 0 !important;
    }
    .main-header p {
        color: #E2F2E9 !important;
        font-size: 0.88rem !important;
        margin: 3px 0 0 0 !important;
    }
    .stat-card {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-left: 5px solid #006837;
        border-radius: 10px;
        padding: 14px 18px;
        margin: 8px 0 14px 0;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.04);
    }
    .stat-label {
        color: #64748B;
        font-size: 0.74rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.6px;
    }
    .stat-value {
        color: #0F172A;
        font-size: 1.32rem;
        font-weight: 700;
        margin-top: 4px;
    }
    .badge-client {
        background: #DCFCE7;
        color: #006837;
        padding: 4px 11px;
        border-radius: 20px;
        font-size: 0.75rem;
        font-weight: 700;
        display: inline-block;
    }
    .empty-state-box {
        background: #F8FAFC;
        border: 2px dashed #CBD5E1;
        border-radius: 12px;
        padding: 32px 20px;
        text-align: center;
        margin: 16px 0;
    }
    div[data-testid="stDataEditor"] {
        margin: 8px 0 16px 0 !important;
    }
    .preview-card {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 12px;
        padding: 16px 20px;
        margin-top: 12px;
        box-shadow: 0 4px 16px rgba(15, 23, 42, 0.06);
    }
    .preview-card-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding-bottom: 12px;
        margin-bottom: 14px;
        border-bottom: 1px solid #E2E8F0;
    }
    .preview-card-title {
        font-size: 1.02rem;
        font-weight: 700;
        color: #0F172A;
        display: flex;
        align-items: center;
        gap: 8px;
    }
    .preview-badge {
        background: #E6F4EA;
        color: #006837;
        border: 1px solid #BBF7D0;
        padding: 4px 10px;
        border-radius: 999px;
        font-size: 0.75rem;
        font-weight: 700;
    }
</style>
""", unsafe_allow_html=True)

# Usuario activo en sesión (SSO SullApps)
current_username = sso_identity.get("username", "fcendra")
current_display_name = sso_identity.get("display_name") or current_username
current_role_label = "Administrador" if sso_identity.get("role") == "admin" else "Usuario SullApps"

# Barra lateral: Logo CertiFlow + Sesión activa SSO
_CERTIFLOW_FULL_LOGO = os.path.join(ASSETS_DIR, "logo_certiflow_full.png")
if os.path.exists(_CERTIFLOW_FULL_LOGO):
    st.sidebar.image(_CERTIFLOW_FULL_LOGO, width=210)

st.sidebar.markdown(f"""
<div style="background: #F1F5F9; border: 1px solid #CBD5E1; border-left: 4px solid #006837; border-radius: 8px; padding: 10px 14px; margin-bottom: 14px;">
    <div style="font-size: 0.72rem; color: #64748B; font-weight: 700; text-transform: uppercase;">Sesión SSO SullApps</div>
    <div style="font-size: 0.95rem; font-weight: 700; color: #0F172A; margin-top: 2px;">👤 {current_display_name}</div>
    <div style="font-size: 0.76rem; color: #006837; font-weight: 600;">@{current_username} · {current_role_label}</div>
</div>
""", unsafe_allow_html=True)

# Inicializar gestor de perfiles
pm = ProfileManager()
all_profiles = pm.list_profiles()

# Encabezado corporativo con Logo Oficial Sullair + CertiFlow
col_head1, col_head2 = st.columns([3, 1.3])
with col_head1:
    st.markdown("""
    <div class="main-header">
        <div>
            <h1>Generador de Certificados de Alquiler y Servicios</h1>
            <p>Emisión y Certificación PDF con Recorte Dinámico y Firma Digital | Sullair Argentina</p>
        </div>
    </div>
    """, unsafe_allow_html=True)
with col_head2:
    if os.path.exists(_CERTIFLOW_FULL_LOGO):
        st.image(_CERTIFLOW_FULL_LOGO, width=220)
    if os.path.exists(LOGO_PATH):
        st.image(LOGO_PATH, width=180)

# Tabs principales (etiquetas compactas para visibilidad total en desktop y móvil)
tab_cert, tab_bulk, tab_perfiles, tab_precios, tab_historial, tab_firma, tab_ayuda = st.tabs([
    "📋 Emisión",
    "🚀 Masivo (Bulk)",
    "🎨 Modelos y Plantillas",
    "💰 Tarifarios (QuoteForge)",
    "📜 Historial",
    "✍️ Firmas",
    "📖 Ayuda"
])

# ==========================================
# TAB 1: EMISIÓN INDIVIDUAL
# ==========================================
with tab_cert:
    with st.sidebar:
        st.markdown("### 🏢 Selección de Cliente")
        
        # Cargar lista de clientes desde la base de datos
        db_clientes = db.get_clientes()
        client_options = [c["nombre"] for c in db_clientes]
        client_options.append("➕ Registrar Nuevo Cliente...")

        selected_client_name = st.selectbox(
            "Cliente:",
            options=client_options,
            index=0,
            key="sb_client_select"
        )

        # Modal/formulario para registrar nuevo cliente
        if selected_client_name == "➕ Registrar Nuevo Cliente...":
            with st.expander("📝 Formulario Nuevo Cliente", expanded=True):
                new_c_name = st.text_input("Razón Social / Nombre:", placeholder="Ej: VISTA ENERGY S.A.").strip()
                new_c_template = st.selectbox("Plantilla PDF Base:", options=["nabors", "pluspetrol", "ypf_noc_iade", "ypf_noc_mensual", "horas_consolidadas"])
                new_c_last = st.number_input("Último N° Certificado Emitido:", min_value=0, value=0)
                new_c_oc = st.text_input("OC / Contrato Habitual:", placeholder="Ej: 4500987621")
                new_c_serv = st.text_input("Servicio / Yacimiento:", placeholder="Ej: Bajada del Palo")
                if st.button("💾 Guardar Cliente", use_container_width=True, type="primary"):
                    if new_c_name:
                        cid = db.save_cliente({
                            "nombre": new_c_name,
                            "template_type": new_c_template,
                            "ultimo_certificado": int(new_c_last),
                            "contrato_nro": new_c_oc,
                            "servicio_defecto": new_c_serv,
                            "oc_np_defecto": new_c_oc
                        })
                        st.success(f"Cliente '{new_c_name}' guardado correctamente.")
                        st.rerun()
                    else:
                        st.error("Ingrese el nombre del cliente.")

            cliente_actual = db_clientes[0] if db_clientes else {"nombre": "NABORS", "template_type": "nabors", "ultimo_certificado": 46}
        else:
            cliente_actual = db.get_cliente(selected_client_name) or {"nombre": selected_client_name, "template_type": "nabors", "ultimo_certificado": 1}

        template_type = cliente_actual.get("template_type", "nabors")
        active_profile = pm.get_profile(template_type) or pm.get_profile("nabors")

        st.caption(f"🎨 Modelo activo: **{all_profiles.get(template_type, template_type)}**")
        with st.expander("🔄 Cambiar modelo de certificado de este cliente", expanded=False):
            _prof_keys = list(all_profiles.keys())
            _cur_idx = _prof_keys.index(template_type) if template_type in _prof_keys else 0
            new_assigned_tpl = st.selectbox(
                "Asignar modelo / plantilla:",
                options=_prof_keys,
                index=_cur_idx,
                format_func=lambda k: all_profiles.get(k, k),
                key=f"reassign_tpl_{cliente_actual.get('id', selected_client_name)}"
            )
            if st.button("Aplicar plantilla al cliente", use_container_width=True, key="btn_apply_tpl_cli"):
                db.save_cliente({
                    "nombre": cliente_actual.get("nombre", selected_client_name),
                    "template_type": new_assigned_tpl,
                    "ultimo_certificado": int(cliente_actual.get("ultimo_certificado", 0)),
                    "contrato_nro": cliente_actual.get("contrato_nro", ""),
                    "servicio_defecto": cliente_actual.get("servicio_defecto", ""),
                    "oc_np_defecto": cliente_actual.get("oc_np_defecto", ""),
                })
                st.success("Plantilla actualizada.")
                st.rerun()
            st.caption("💡 Para crear un modelo nuevo o editar columnas, abrí la pestaña **🎨 Modelos y Plantillas** arriba.")

        st.markdown("---")
        st.markdown("#### ⚡ Opciones de Certificación")

        show_dates = st.checkbox("Mostrar Fechas Inicio / Fin", value=True, key=f"opt_dates_{template_type}")
        show_tariffs = st.checkbox("Mostrar Tarifas y Montos", value=True, key=f"opt_tariffs_{template_type}")
        show_signature = st.checkbox("Incluir Firma Digital", value=True, key=f"opt_sig_{template_type}")
        show_obs = st.checkbox("Incluir Observaciones", value=True, key=f"opt_obs_{template_type}")

        include_other_charges = False
        if template_type == "pluspetrol":
            include_other_charges = st.checkbox("Incluir Tabla de Otros Cargos (Fletes/Seguros)", value=True, key="opt_oc_plus")

        st.markdown("---")
        st.markdown("#### 📝 Metadatos del Encabezado")

        # Calcular sugerencia del número de certificado siguiente (recordar último índice)
        ultimo_idx = int(cliente_actual.get("ultimo_certificado", 0))
        siguiente_nro = str(ultimo_idx + 1) if ultimo_idx > 0 else "1"

        def get_meta_val(field: str, label: str, default_val: str, is_area: bool = False) -> str:
            k = f"meta_{cliente_actual.get('id', 'cli')}_{field}"
            if k not in st.session_state:
                st.session_state[k] = default_val
            if is_area:
                return st.text_area(label, key=k, height=75)
            return st.text_input(label, key=k)

        meta_inputs = {}

        if template_type == "nabors":
            meta_inputs["certificado_nro"] = get_meta_val("cert_nro", "Certificado N°:", siguiente_nro)
            meta_inputs["cliente"] = get_meta_val("cliente", "Cliente:", cliente_actual.get("nombre", "NABORS"))
            meta_inputs["servicio"] = get_meta_val("servicio", "Servicio:", cliente_actual.get("servicio_defecto", "F10"))
            meta_inputs["oc_np"] = get_meta_val("oc_np", "OC / NP N°:", cliente_actual.get("oc_np_defecto", "19084166"))
            meta_inputs["sucursal"] = cliente_actual.get("sucursal", "Sucursal NQN y Valle")
            meta_inputs["direccion"] = cliente_actual.get("direccion", "Industriales Neuquinos 2920, PIN")
            meta_inputs["telefono"] = cliente_actual.get("telefono", "T:[0299] 4782500")

        elif template_type == "ypf_noc_iade":
            meta_inputs["titulo"] = get_meta_val("titulo", "Título:", "REPARACIONES DE EQUIPOS")
            meta_inputs["contrato_sap"] = get_meta_val("contrato_sap", "Contrato SAP:", cliente_actual.get("contrato_nro", "4900102848"))
            meta_inputs["almacen"] = get_meta_val("almacen", "Almacén:", "NOC")
            meta_inputs["subtotal_label"] = "SUBTOTOTAL"

        elif template_type == "ypf_noc_mensual":
            meta_inputs["titulo"] = get_meta_val("titulo", "Título:", "SERVICIO ALQUILER DE EQUIPOS")
            meta_inputs["contrato_sap"] = get_meta_val("contrato_sap", "Contrato SAP:", cliente_actual.get("contrato_nro", "4900114308"))
            meta_inputs["almacen"] = get_meta_val("almacen", "Almacén:", "NOC")
            meta_inputs["periodo"] = get_meta_val("periodo", "Período:", "21/09/2026 al 20/10/2026")

        elif template_type == "pluspetrol":
            meta_inputs["certificado_nro"] = get_meta_val("cert_nro", "Certificado N°:", siguiente_nro)
            meta_inputs["cliente"] = get_meta_val("cliente", "Cliente:", cliente_actual.get("nombre", "PLUSPETROL S.A."))
            meta_inputs["obra"] = get_meta_val("obra", "Obra / Yacimiento:", cliente_actual.get("servicio_defecto", "Yacimiento La Calera"))
            meta_inputs["periodo"] = get_meta_val("periodo", "Período:", "01/10/2026 al 31/10/2026")
            meta_inputs["oc_np"] = get_meta_val("oc_np", "OC / NP N°:", cliente_actual.get("oc_np_defecto", "4500987621"))

        elif template_type == "horas_consolidadas":
            meta_inputs["certificado_nro"] = get_meta_val("cert_nro", "Certificado N°:", siguiente_nro)
            meta_inputs["cliente"] = get_meta_val("cliente", "Cliente:", cliente_actual.get("nombre", "CLIENTE POOL"))
            meta_inputs["servicio"] = get_meta_val("servicio", "Servicio / Obra:", cliente_actual.get("servicio_defecto", "Pool de Equipos"))
            meta_inputs["periodo"] = get_meta_val("periodo", "Período:", "01/11/2026 al 30/11/2026")
            meta_inputs["oc_np"] = get_meta_val("oc_np", "OC / NP N°:", cliente_actual.get("oc_np_defecto", "-"))
            meta_inputs["moneda"] = get_meta_val("moneda", "Moneda:", "USD")
            st.markdown("##### ⏱️ Parámetros del Pool de Horas")
            meta_inputs["horas_contratadas"] = get_meta_val("horas_contratadas", "Horas de uso contratadas:", "460")
            meta_inputs["valor_hora_extra"] = get_meta_val("valor_hora_extra", "Valor Hora Extra:", "133")
            meta_inputs["tarifa_base"] = get_meta_val("tarifa_base", "Tarifa Base:", "61180")
            meta_inputs["sucursal"] = cliente_actual.get("sucursal", "Sucursal NQN y Valle")
            meta_inputs["direccion"] = cliente_actual.get("direccion", "Industriales Neuquinos 2920, PIN")
            meta_inputs["telefono"] = cliente_actual.get("telefono", "T:[0299] 4782500")

        # Firmante y Selección de Firma del Usuario
        st.markdown("---")
        st.markdown("#### 🖋️ Firma del Responsable")
        user_sigs = db.get_user_signatures(current_username)
        sig_options = {}
        if user_sigs:
            for s in user_sigs:
                label = f"{s['alias']} ({s['nombre_firmante']})" + (" ⭐" if s['is_default'] else "")
                sig_options[label] = s
            selected_sig_label = st.selectbox("Firma a Estampar:", options=list(sig_options.keys()))
            chosen_sig = sig_options[selected_sig_label]
            meta_inputs["firmante_nombre"] = get_meta_val("firmante_nombre", "Nombre:", chosen_sig["nombre_firmante"])
            meta_inputs["firmante_cargo"] = get_meta_val("firmante_cargo", "Cargo:", chosen_sig["cargo"])
            meta_inputs["firma_source"] = chosen_sig["firma_png_base64"]
        else:
            meta_inputs["firmante_nombre"] = get_meta_val("firmante_nombre", "Nombre:", current_display_name)
            meta_inputs["firmante_cargo"] = get_meta_val("firmante_cargo", "Cargo:", "Comercial Alquileres")
            meta_inputs["firma_source"] = None

        if show_obs:
            meta_inputs["observacion"] = get_meta_val("obs", "Observaciones / Deducciones:", "", is_area=True)
            meta_inputs["observaciones"] = meta_inputs["observacion"]

    # ÁREA PRINCIPAL: Carga y Edición de Datos
    col_up1, col_up2, col_up3 = st.columns([3, 1.5, 1.5])
    with col_up1:
        uploaded_file = st.file_uploader(
            f"📂 Cargar archivo Excel (.xlsx) para {cliente_actual.get('nombre')}:",
            type=["xlsx", "xls"],
            key=f"uploader_{template_type}"
        )
    with col_up2:
        st.write("")
        st.write("")
        btn_cargar_muestra = st.button("🔄 Cargar Muestra", use_container_width=True)
    with col_up3:
        st.write("")
        st.write("")
        sample_path = get_sample_file_path(template_type)
        if sample_path and os.path.exists(sample_path):
            with open(sample_path, "rb") as sf:
                st.download_button(
                    "📥 Descargar Plantilla",
                    data=sf.read(),
                    file_name=f"plantilla_{template_type}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True
                )

    data_key = f"df_data_{cliente_actual.get('id', 'cli')}_{template_type}"
    editor_key = f"editor_{cliente_actual.get('id', 'cli')}_{template_type}"

    # Lógica de carga
    if uploaded_file is not None:
        try:
            df_loaded = load_excel_file(uploaded_file, active_profile)
            st.session_state[data_key] = df_loaded
            st.session_state.pop(editor_key, None)
            st.success("✅ Archivo Excel cargado y normalizado exitosamente.")
        except Exception as e:
            st.error(f"Error al leer el archivo Excel: {e}")

    elif btn_cargar_muestra:
        if template_type == "horas_consolidadas":
            df_sample = pd.DataFrame([
                {"_incluir": True, "GRUPO": "Pool 1", "SERIE": "56764", "INTERNO": "E061578", "HORAS DE USO REGISTRADAS": 323.2},
                {"_incluir": True, "GRUPO": "Pool 1", "SERIE": "56772", "INTERNO": "E061872", "HORAS DE USO REGISTRADAS": 294.8},
            ])
            st.session_state[data_key] = df_sample
            st.session_state.pop(editor_key, None)
            st.rerun()
        elif sample_path and os.path.exists(sample_path):
            try:
                df_sample = load_excel_file(sample_path, active_profile)
                st.session_state[data_key] = df_sample
                st.session_state.pop(editor_key, None)
                st.rerun()
            except Exception as e:
                st.error(f"Error al cargar muestra: {e}")

    # Obtener DataFrame: si no hay datos, inicializar VACÍO (no precargar datos)
    if data_key not in st.session_state:
        target_cols = [c.get("title") for c in active_profile.get("columns", [])]
        empty_dict = {"_incluir": pd.Series(dtype=bool)}
        for c in target_cols:
            empty_dict[c] = pd.Series(dtype=object)
        st.session_state[data_key] = pd.DataFrame(empty_dict)

    current_df = st.session_state.get(data_key, pd.DataFrame())

    if current_df.empty:
        st.markdown(f"""
        <div class="empty-state-box">
            <h3 style="color: #334155; margin-bottom: 8px;">Planilla en Blanco Lista</h3>
            <p style="color: #64748B; font-size: 0.95rem; margin-bottom: 16px;">
                No hay ítems precargados para <b>{cliente_actual.get('nombre')}</b>.<br>
                Sube tu archivo Excel con el botón superior, haz clic en <b>'Cargar Muestra'</b> para probar con datos reales, o agrega filas en la tabla inferior.
            </p>
        </div>
        """, unsafe_allow_html=True)

    # Botones de acción rápida sobre la planilla
    col_act1, col_act2, col_act3 = st.columns([2, 1.5, 1.5])
    with col_act1:
        st.markdown("#### 📊 Revisión y Edición Interactiva de Datos")
    with col_act2:
        calc_mode = active_profile.get("calc_mode", "diario")
        if st.button("⚡ Recalcular y Sincronizar Totales", use_container_width=True):
            if not current_df.empty:
                st.session_state[data_key] = auto_calculate_dataframe(current_df, calc_mode=calc_mode)
                st.rerun()
    with col_act3:
        if st.button("🗑️ Limpiar Planilla", use_container_width=True):
            target_cols = [c.get("title") for c in active_profile.get("columns", [])]
            empty_dict = {"_incluir": pd.Series(dtype=bool)}
            for c in target_cols:
                empty_dict[c] = pd.Series(dtype=object)
            st.session_state[data_key] = pd.DataFrame(empty_dict)
            st.rerun()

    # Asegurar tipo booleano estricto en '_incluir' para evitar StreamlitAPIException en CheckboxColumn
    if "_incluir" not in current_df.columns:
        current_df.insert(0, "_incluir", pd.Series(True, index=current_df.index, dtype=bool))
    else:
        current_df["_incluir"] = current_df["_incluir"].fillna(True).astype(bool)
    
    # Sanitizar explícitamente el session_state para purgar cualquier residuo de float de sesiones previas
    st.session_state[data_key] = current_df

    # Editor de datos interactivo
    edited_df = st.data_editor(
        current_df,
        num_rows="dynamic",
        use_container_width=True,
        column_config={
            "_incluir": st.column_config.CheckboxColumn("Incluir en PDF", default=True)
        },
        key=editor_key
    )

    # Auto-cálculo si hay valores
    if not edited_df.empty:
        edited_df = auto_calculate_dataframe(edited_df, calc_mode=active_profile.get("calc_mode", "diario"))

        # Métricas de la planilla
        incluidos = edited_df[edited_df.get("_incluir", True)] if "_incluir" in edited_df.columns else edited_df
        total_items = len(incluidos)
        total_monto = 0.0
        for _, r in edited_df.iterrows():
            if r.get("_incluir", True):
                total_monto += pm.calculate_row_total(r.to_dict(), active_profile.get("calc_mode", "diario"))

        kpi1, kpi2, kpi3, kpi4 = st.columns(4)
        with kpi1:
            st.markdown(f"""
            <div class="stat-card">
                <div class="stat-label">Cliente Seleccionado</div>
                <div class="stat-value" style="font-size: 1.1rem; color: #00853E;">{cliente_actual.get('nombre')}</div>
            </div>
            """, unsafe_allow_html=True)
        with kpi2:
            st.markdown(f"""
            <div class="stat-card">
                <div class="stat-label">Ítems a Certificar</div>
                <div class="stat-value">{total_items} / {len(edited_df)}</div>
            </div>
            """, unsafe_allow_html=True)
        with kpi3:
            st.markdown(f"""
            <div class="stat-card">
                <div class="stat-label">Modalidad Tarifaria</div>
                <div class="stat-value" style="font-size: 1.1rem;">{active_profile.get('calc_mode', 'diario').upper()}</div>
            </div>
            """, unsafe_allow_html=True)
        with kpi4:
            st.markdown(f"""
            <div class="stat-card">
                <div class="stat-label">Total Certificado</div>
                <div class="stat-value" style="color: #047857;">{format_arg_currency(total_monto, symbol='USD')}</div>
            </div>
            """, unsafe_allow_html=True)

        # Tabla de Otros Cargos para Pluspetrol
        if include_other_charges and template_type == "pluspetrol":
            st.markdown("#### 🚚 Tabla de Otros Cargos (Fletes, Seguros, Lavado)")
            oc_key = f"df_otros_cargos_{cliente_actual.get('id', 'cli')}"
            if oc_key not in st.session_state:
                st.session_state[oc_key] = pd.DataFrame({
                    "CONCEPTO": ["Flete de entrega y retiro en base", "Seguro técnico operativo mensual"],
                    "CANTIDAD": [2, 1],
                    "TARIFA UNIT (USD)": [350.0, 180.0]
                })
            edited_oc_df = st.data_editor(
                st.session_state[oc_key],
                num_rows="dynamic",
                use_container_width=True,
                key=f"editor_oc_{cliente_actual.get('id', 'cli')}"
            )
            meta_inputs["otros_cargos_df"] = edited_oc_df

        st.markdown("---")

        # GENERACIÓN Y PREVISUALIZACIÓN PDF
        col_gen_btn, col_down_btn = st.columns([2, 2])
        render_options = {
            "show_dates": show_dates,
            "show_tariffs": show_tariffs,
            "show_signature": show_signature,
            "show_observations": show_obs,
            "include_other_charges": include_other_charges,
            "trim_frame": True,
            "profile_columns": active_profile.get("columns", [])
        }

        generator = get_generator_by_template(template_type)

        try:
            pdf_buffer = io.BytesIO()
            pdf_bytes = generator.build_pdf(
                buffer=pdf_buffer,
                metadata=meta_inputs,
                df_data=edited_df,
                options=render_options
            )
            # Recorte automático estricto de hoja
            pdf_bytes = crop_pdf_to_content(pdf_bytes, margin_bottom=24.0)

            clean_cname = "".join(c for c in cliente_actual.get("nombre", "") if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_")
            cert_id = meta_inputs.get("certificado_nro") or meta_inputs.get("contrato_sap", "1")
            download_filename = f"Certificado_{clean_cname}_{cert_id}.pdf"

            with col_gen_btn:
                st.success(f"📄 Certificado PDF generado con éxito ({len(pdf_bytes):,} bytes).")

            with col_down_btn:
                if st.download_button(
                    label=f"💾 Descargar {download_filename}",
                    data=pdf_bytes,
                    file_name=download_filename,
                    mime="application/pdf",
                    use_container_width=True,
                    type="primary"
                ):
                    # Registrar emisión en base de datos al descargar
                    db.add_historial({
                        "cliente": cliente_actual.get("nombre", ""),
                        "certificado_nro": str(cert_id),
                        "fecha_emision": datetime.date.today().strftime("%d/%m/%Y"),
                        "servicio_obra": meta_inputs.get("servicio") or meta_inputs.get("obra", ""),
                        "oc_np": meta_inputs.get("oc_np", ""),
                        "total_monto": total_monto,
                        "moneda": "USD",
                        "usuario": current_username,
                        "items_count": total_items,
                        "metadata": meta_inputs,
                        "items": edited_df.to_dict(orient="records")
                    })

            # Previsualización gráfica en vivo (Tarjeta pulida)
            st.markdown(f"""
            <div class="preview-card">
                <div class="preview-card-header">
                    <div class="preview-card-title">👁️ Vista Previa en Vivo del Certificado</div>
                    <div style="display:flex; gap:8px; align-items:center;">
                        <span class="preview-badge">{cliente_actual.get('nombre')}</span>
                        <span class="preview-badge">Certificado #{cert_id}</span>
                        <span class="preview-badge">Recorte Dinámico Activo</span>
                    </div>
                </div>
            </div>
            """, unsafe_allow_html=True)
            preview_images = pdf_bytes_to_images(pdf_bytes, dpi=160)
            if preview_images:
                for idx, img_bytes in enumerate(preview_images):
                    st.image(img_bytes, use_container_width=True)

        except Exception as e:
            st.error(f"Error generando el documento PDF: {e}")
            import traceback
            st.code(traceback.format_exc())

# ==========================================
# TAB 2: GENERACIÓN MASIVA (BULK)
# ==========================================
with tab_bulk:
    st.markdown("### 🚀 Generación de Certificados en Lote (Bulk)")
    st.write("Sube una planilla Excel con múltiples certificados o equipos. El sistema los procesará en lote, recortará cada PDF automáticamente y te entregará un archivo ZIP descargable con un solo clic.")

    col_b_info, col_b_tmpl = st.columns([3, 1.5])
    with col_b_info:
        st.info("💡 La planilla debe contener las columnas `CLIENTE`, `CERTIFICADO_NRO`, `INICIO`, `FIN`, `DIAS_ALQ`, `CANT_EQUIPOS`, `MODALIDAD` (diario/semanal/mensual) y `TARIFA`.")
    with col_b_tmpl:
        bulk_tmpl_bytes = generate_bulk_excel_template()
        st.download_button(
            "📥 Descargar Plantilla Bulk Oficial",
            data=bulk_tmpl_bytes,
            file_name="Plantilla_Carga_Masiva_Certificados.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True
        )

    uploaded_bulk = st.file_uploader("📂 Cargar archivo Excel Bulk (.xlsx):", type=["xlsx", "xls"], key="uploader_bulk")
    
    col_b_opt1, col_b_opt2, col_b_opt3 = st.columns(3)
    with col_b_opt1:
        default_bulk_mod = st.selectbox("Modalidad por defecto si está en blanco:", options=["diario", "semanal", "mensual", "fijo"], index=0)
    with col_b_opt2:
        bulk_signer_name = st.text_input("Firmante en Lote:", value=current_display_name)
    with col_b_opt3:
        bulk_signer_role = st.text_input("Cargo del Firmante:", value="Comercial Alquileres")

    if uploaded_bulk is not None:
        try:
            df_preview_bulk = pd.read_excel(uploaded_bulk)
            st.markdown(f"#### 🔍 Vista Previa del Archivo Cargado ({len(df_preview_bulk)} filas)")
            st.dataframe(df_preview_bulk.head(15), use_container_width=True)

            if st.button("🚀 Procesar Certificados y Generar ZIP", type="primary", use_container_width=True):
                with sullapps_spinner("reports"):
                    uploaded_bulk.seek(0)
                    bulk_options = {
                        "show_dates": show_dates,
                        "show_tariffs": show_tariffs,
                        "show_signature": show_signature,
                        "show_observations": show_obs,
                        "trim_frame": True
                    }
                    selected_sig_src = meta_inputs.get("firma_source")
                    zip_data, summary = process_bulk_excel(
                        uploaded_bulk,
                        default_modalidad=default_bulk_mod,
                        signer_name=bulk_signer_name,
                        signer_role=bulk_signer_role,
                        signature_source=selected_sig_src,
                        user_name=current_username,
                        options=bulk_options
                    )

                celebrate_success(f"¡Proceso completado! Se generaron {len(summary)} certificados exitosamente.")
                
                # Tabla de resumen
                st.dataframe(pd.DataFrame(summary), use_container_width=True)

                st.download_button(
                    label=f"💾 Descargar Archivo Comprimido ({len(summary)} Certificados en ZIP)",
                    data=zip_data,
                    file_name=f"Certificados_Sullair_Lote_{datetime.date.today().strftime('%Y%m%d')}.zip",
                    mime="application/zip",
                    use_container_width=True,
                    type="primary"
                )
        except Exception as e:
            st.error(f"Error procesando archivo masivo: {e}")

# ==========================================
# TAB 3: HISTORIAL DE CERTIFICADOS
# ==========================================
with tab_historial:
    st.markdown("### 📜 Historial de Certificados Emitidos")
    st.write("Consulta, filtra y recupera información de los certificados generados por cualquier usuario del equipo.")

    col_h_f1, col_h_f2 = st.columns([2, 1])
    with col_h_f1:
        clientes_hist = ["TODOS"] + [c["nombre"] for c in db.get_clientes()]
        filtro_cliente = st.selectbox("Filtrar por Cliente:", options=clientes_hist, index=0)
    with col_h_f2:
        limite_hist = st.selectbox("Registros a mostrar:", options=[50, 100, 200, 500], index=1)

    historial_data = db.get_historial(cliente_filtro=filtro_cliente, limit=limite_hist)

    if historial_data:
        df_hist = pd.DataFrame(historial_data)
        
        # Tarjetas de estadísticas
        monto_total_acum = df_hist["total_monto"].sum()
        h_kpi1, h_kpi2, h_kpi3 = st.columns(3)
        with h_kpi1:
            st.markdown(f"""
            <div class="stat-card">
                <div class="stat-label">Certificados Emitidos</div>
                <div class="stat-value">{len(df_hist)}</div>
            </div>
            """, unsafe_allow_html=True)
        with h_kpi2:
            st.markdown(f"""
            <div class="stat-card">
                <div class="stat-label">Monto Total Facturado (USD)</div>
                <div class="stat-value" style="color: #047857;">{format_arg_currency(monto_total_acum, symbol='USD')}</div>
            </div>
            """, unsafe_allow_html=True)
        with h_kpi3:
            st.markdown(f"""
            <div class="stat-card">
                <div class="stat-label">Clientes en Registros</div>
                <div class="stat-value">{df_hist['cliente'].nunique()}</div>
            </div>
            """, unsafe_allow_html=True)

        st.markdown("---")
        # Columnas para mostrar en tabla amigable
        cols_display = ["id", "cliente", "certificado_nro", "fecha_emision", "servicio_obra", "oc_np", "total_monto", "usuario", "items_count", "created_at"]
        st.dataframe(
            df_hist[cols_display],
            use_container_width=True,
            column_config={
                "id": "ID",
                "cliente": "Cliente",
                "certificado_nro": "Certificado N°",
                "fecha_emision": "Fecha",
                "servicio_obra": "Servicio / Obra",
                "oc_np": "OC / NP",
                "total_monto": st.column_config.NumberColumn("Total USD", format="$%.2f"),
                "usuario": "Usuario",
                "items_count": "Cant Equipos",
                "created_at": "Registrado El"
            }
        )
    else:
        st.info("No hay registros en el historial para el filtro seleccionado.")

# ==========================================
# TAB 4: CONTRATOS Y TARIFARIOS (INTEGRADO CON QUOTEFORGE)
# ==========================================
with tab_precios:
    col_qf_hdr, col_qf_btn = st.columns([3, 1.2])
    with col_qf_hdr:
        st.markdown("### 💰 Contratos y Tarifarios desde QuoteForge")
        st.caption("Los acuerdos comerciales por cliente y el catálogo oficial se consultan directamente desde la base cifrada de **QuoteForge**.")
    with col_qf_btn:
        if st.button("🔄 Sincronizar QuoteForge", use_container_width=True, type="primary"):
            fetch_quoteforge_tarifarios.clear()
            st.rerun()

    sso_role_curr = (st.session_state.get("_sullapps_sso_payload") or {}).get("role", "user")
    qf_data = fetch_quoteforge_tarifarios(current_username, sso_role_curr)

    if qf_data.get("ok"):
        qf_lists = qf_data.get("client_lists") or []
        qf_official = qf_data.get("official") or []

        st.markdown("#### 🔐 Listas Particulares / Contratos por Cliente (QuoteForge)")
        if qf_lists:
            qf_list_map = {f"{lst.get('client_name', 'Sin nombre')} ({lst.get('item_count', 0)} equipos)": lst for lst in qf_lists}
            sel_qf_label = st.selectbox("Seleccionar Contrato / Lista de QuoteForge:", options=list(qf_list_map.keys()), key="qf_contract_sel")
            sel_qf_obj = qf_list_map[sel_qf_label]
            if sel_qf_obj.get("conditions"):
                st.info(f"📋 **Condiciones del acuerdo:** {sel_qf_obj['conditions']}")
            qf_items = sel_qf_obj.get("items") or []
            if qf_items:
                df_qf_cli = pd.DataFrame(qf_items)
                show_cols = [c for c in ["modelo", "articulo", "familia", "usd_dia", "usd_sem", "usd_mes", "descuento", "condiciones"] if c in df_qf_cli.columns]
                st.dataframe(df_qf_cli[show_cols], use_container_width=True, hide_index=True)

                col_imp1, col_imp2 = st.columns([2, 1.5])
                with col_imp1:
                    target_cf_cli = st.selectbox(
                        "Vincular / copiar estas tarifas al cliente en CertiFlow:",
                        options=[c["nombre"] for c in db.get_clientes()],
                        key="qf_imp_target_cli"
                    )
                with col_imp2:
                    st.write("")
                    if st.button("⬇️ Sincronizar al Tarifario del Cliente", use_container_width=True):
                        imported_cnt = 0
                        for it in qf_items:
                            mod_name = str(it.get("modelo") or "").strip()
                            if not mod_name:
                                continue
                            db.save_item_precio({
                                "cliente_id": target_cf_cli,
                                "equipo": mod_name,
                                "marca": str(it.get("familia") or "Sullair"),
                                "modelo": mod_name,
                                "tarifa_diaria": float(it.get("usd_dia") or 0),
                                "tarifa_semanal": float(it.get("usd_sem") or 0),
                                "tarifa_mensual": float(it.get("usd_mes") or 0),
                                "modalidad_defecto": "mensual" if it.get("usd_mes") else "diario",
                                "moneda": "USD",
                                "observaciones": str(it.get("condiciones") or f"QuoteForge: {sel_qf_obj.get('client_name', '')}"),
                            })
                            imported_cnt += 1
                        st.success(f"✅ Se sincronizaron {imported_cnt} tarifas de QuoteForge en '{target_cf_cli}'.")
                        st.rerun()
            else:
                st.info("Esta lista particular de QuoteForge no tiene equipos cargados todavía.")
        else:
            st.info("No hay listas particulares visibles para tu usuario en QuoteForge (podés cargarlas desde la app QuoteForge).")

        with st.expander(f"📘 Ver Catálogo Oficial QuoteForge ({len(qf_official)} equipos)", expanded=False):
            q_search_off = st.text_input("Buscar modelo, código o familia en catálogo oficial:", key="qf_off_search").strip().lower()
            df_off = pd.DataFrame(qf_official)
            if not df_off.empty:
                if q_search_off:
                    mask = df_off.apply(lambda row: q_search_off in " ".join(row.astype(str)).lower(), axis=1)
                    df_off = df_off[mask]
                st.dataframe(df_off, use_container_width=True, hide_index=True)
    else:
        st.warning(f"⚠️ No se pudo sincronizar con QuoteForge en este momento: {qf_data.get('error', 'Error desconocido')}")

    st.markdown("---")
    st.markdown("#### 📂 Tarifario Local en CertiFlow (Respaldo / Sincronizado)")
    cliente_precio_sel = st.selectbox("Seleccionar Cliente:", options=[c["nombre"] for c in db.get_clientes()], key="cf_local_precio_cli")
    
    precios_existentes = db.get_precios_cliente(cliente_precio_sel)
    if precios_existentes:
        df_p = pd.DataFrame(precios_existentes)[["equipo", "marca", "modelo", "tarifa_diaria", "tarifa_semanal", "tarifa_mensual", "modalidad_defecto", "moneda", "observaciones"]]
        st.dataframe(df_p, use_container_width=True)
    else:
        st.info(f"Aún no hay tarifas locales para {cliente_precio_sel}. Podés sincronizarlas desde QuoteForge arriba o agregar un ítem manual abajo.")

    with st.expander("➕ Agregar Ítem al Tarifario", expanded=False):
        with st.form("form_add_precio"):
            c_eq = st.text_input("Descripción del Equipo:", placeholder="Ej: Compresor 375Q")
            col_eq1, col_eq2 = st.columns(2)
            with col_eq1:
                c_marca = st.text_input("Marca:", value="Sullair")
                c_td = st.number_input("Tarifa Diaria (USD):", min_value=0.0, value=150.0, step=10.0)
                c_tm = st.number_input("Tarifa Mensual (USD):", min_value=0.0, value=3500.0, step=100.0)
            with col_eq2:
                c_modelo = st.text_input("Modelo:", value="375Q")
                c_ts = st.number_input("Tarifa Semanal (USD):", min_value=0.0, value=900.0, step=50.0)
                c_mod = st.selectbox("Modalidad Habitual:", options=["diario", "semanal", "mensual", "fijo"])
            
            c_obs = st.text_input("Observaciones / Notas:", placeholder="Tarifa según contrato vigente")
            if st.form_submit_button("💾 Guardar Tarifa", type="primary"):
                if c_eq:
                    db.save_item_precio({
                        "cliente_id": cliente_precio_sel,
                        "equipo": c_eq,
                        "marca": c_marca,
                        "modelo": c_modelo,
                        "tarifa_diaria": c_td,
                        "tarifa_semanal": c_ts,
                        "tarifa_mensual": c_tm,
                        "modalidad_defecto": c_mod,
                        "moneda": "USD",
                        "observaciones": c_obs
                    })
                    st.success("Tarifa guardada correctamente.")
                    st.rerun()

# ==========================================
# TAB 5: GESTIÓN DE FIRMA Y LOGO
# ==========================================
with tab_firma:
    st.markdown("### ✍️ Biblioteca de Firmas de Usuario y Logo Sullair")
    st.write(f"Gestiona tus firmas digitales personales registradas para **{current_display_name}** (`{current_username}`). Puedes subir una imagen escaneada o dibujarla en pantalla.")

    col_sig_list, col_sig_add = st.columns([1.2, 1.8])

    with col_sig_list:
        st.markdown("#### 📂 Mis Firmas Registradas")
        user_sigs = db.get_user_signatures(current_username)
        if user_sigs:
            for s in user_sigs:
                st.markdown(f"**{s['alias']}** {'⭐ *(Predeterminada)*' if s['is_default'] else ''}")
                st.caption(f"{s['nombre_firmante']} — {s['cargo']}")
                pil_s = base64_to_pil(s["firma_png_base64"])
                if pil_s:
                    st.image(pil_s, width=180)
                
                col_btn_def, col_btn_del = st.columns(2)
                with col_btn_def:
                    if not s['is_default']:
                        if st.button("Hacer Default", key=f"def_{s['id']}"):
                            db.set_default_signature(current_username, s["id"])
                            st.rerun()
                with col_btn_del:
                    if st.button("Eliminar", key=f"del_{s['id']}"):
                        db.delete_signature(current_username, s["id"])
                        st.rerun()
                st.markdown("---")
        else:
            st.info("No tienes firmas registradas aún. Utiliza el formulario contiguo para registrar tu primera firma.")

    with col_sig_add:
        tab_subir, tab_dibujar = st.tabs(["📤 Subir Firma (PNG/JPG)", "✏️ Dibujar en Pantalla"])
        
        with tab_subir:
            st.markdown("##### Subir Imagen de Firma")
            st.caption("💡 Se detectará automáticamente la transparencia si subes un archivo PNG, o se removerá el fondo blanco si es una foto de papel.")
            up_sig_file = st.file_uploader("Selecciona archivo de imagen:", type=["png", "jpg", "jpeg"], key="up_sig_user")
            
            sig_alias = st.text_input("Nombre / Alias de la Firma:", value="Firma Principal", key="sig_alias_input")
            sig_name = st.text_input("Nombre y Apellido:", value=current_display_name, key="sig_name_input")
            sig_role = st.text_input("Cargo / Sector:", value="Comercial Alquileres", key="sig_role_input")
            sig_make_def = st.checkbox("Establecer como firma predeterminada", value=True, key="sig_def_input")

            if up_sig_file is not None:
                orig_img = Image.open(up_sig_file)
                clean_sig = make_transparent_signature(orig_img)
                st.markdown("<p style='font-size: 0.85rem; color: #475569; margin-bottom: 4px;'><b>Vista previa de firma (sobre fondo blanco):</b></p>", unsafe_allow_html=True)
                st.image(clean_sig, width=220)

                if st.button("💾 Guardar en Mi Perfil", type="primary", key="btn_save_up_sig"):
                    b64_uri = pil_to_base64_data_uri(clean_sig)
                    db.save_user_signature(
                        usuario=current_username,
                        nombre_firmante=sig_name,
                        cargo=sig_role,
                        alias=sig_alias,
                        firma_png_base64=b64_uri,
                        is_default=sig_make_def
                    )
                    st.success("✅ Firma registrada y guardada exitosamente.")
                    st.rerun()
                    st.success("✅ Firma registrada y guardada exitosamente.")
                    st.rerun()

        with tab_dibujar:
            st.markdown("##### Lienzo de Dibujo Táctil / Mouse")
            st.components.v1.html(get_html5_signature_pad_html(), height=260)
            st.caption("Una vez descargada la firma dibujada, puedes subirla en la pestaña 'Subir Firma' para agregarla a tu biblioteca permanente.")

    st.markdown("---")
    st.markdown("#### 🏢 Logo Corporativo Sullair Argentina")
    if os.path.exists(LOGO_PATH):
        st.image(LOGO_PATH, width=320, caption="Isotipo y Logotipo Oficial de Sullair Argentina")
    else:
        st.warning("⚠️ No se encontró el logo en assets/logo_sullair.png")

# ==========================================
# TAB 6: PERFILES Y PLANTILLAS (MODELOS DE CERTIFICADO)
# ==========================================
with tab_perfiles:
    st.markdown("### 🎨 Modelos y Plantillas de Certificados")
    st.write("Creá un modelo de certificado nuevo desde cero o editá cualquiera de los existentes (columnas, tipos de dato, precios y estructura PDF).")

    if "cf_creating_new_profile" not in st.session_state:
        st.session_state["cf_creating_new_profile"] = False

    col_p_list, col_p_edit = st.columns([1, 2])
    with col_p_list:
        st.markdown("#### Modelos Existentes")
        if st.button("➕ Crear Nuevo Modelo de Certificado", type="primary", use_container_width=True):
            st.session_state["cf_creating_new_profile"] = True
            st.rerun()

        prof_to_edit = st.radio(
            "Seleccionar modelo para editar:",
            options=list(all_profiles.keys()),
            format_func=lambda x: all_profiles.get(x, x),
            key="p_edit_radio"
        )
        if st.session_state.get("cf_creating_new_profile"):
            if st.button("↩️ Volver a editar modelo existente", use_container_width=True):
                st.session_state["cf_creating_new_profile"] = False
                st.rerun()
        elif prof_to_edit not in ["nabors", "ypf_noc_iade", "ypf_noc_mensual", "pluspetrol", "horas_consolidadas"]:
            st.markdown("---")
            if st.button("🗑️ Eliminar este Modelo", use_container_width=True):
                if pm.delete_profile(prof_to_edit):
                    st.success(f"Modelo '{prof_to_edit}' eliminado.")
                    st.rerun()

    with col_p_edit:
        is_new_mode = bool(st.session_state.get("cf_creating_new_profile", False))
        target_prof_data = {
            "id": "",
            "name": "Nuevo Modelo Personalizado",
            "template_type": "nabors",
            "calc_mode": "diario",
            "description": "Plantilla personalizada",
            "default_metadata": {"cliente": "NUEVO CLIENTE", "certificado_nro": "1"},
            "options": {"show_dates": True, "show_tariffs": True, "show_signature": True, "show_observations": True},
            "columns": [
                {"key": "equipo", "title": "EQUIPO", "visible": True, "width_ratio": 3.0, "align": "LEFT", "data_type": "texto"},
                {"key": "dias_alq", "title": "DÍAS ALQ", "visible": True, "width_ratio": 1.1, "align": "CENTER", "data_type": "numero"},
                {"key": "tarifa", "title": "TARIFA", "visible": True, "width_ratio": 1.4, "align": "RIGHT", "data_type": "moneda"},
                {"key": "total", "title": "TOTAL", "visible": True, "width_ratio": 1.5, "align": "RIGHT", "data_type": "moneda"}
            ]
        } if is_new_mode else (pm.get_profile(prof_to_edit) or {})

        with st.form("form_perfil"):
            if is_new_mode:
                st.markdown("#### ✨ Creando Nuevo Modelo de Certificado")
                p_custom_id = st.text_input("Identificador único (sin espacios, ej: dls_mensual):", value="").strip().lower().replace(" ", "_")
            else:
                st.markdown(f"#### ✏️ Editando Modelo: `{target_prof_data.get('id')}`")
                p_custom_id = target_prof_data.get("id", prof_to_edit)
            p_name = st.text_input("Nombre Descriptivo del Modelo:", value=target_prof_data.get("name", ""))
            _tpl_opts = ["nabors", "ypf_noc_iade", "ypf_noc_mensual", "pluspetrol", "horas_consolidadas"]
            _curr_tpl = target_prof_data.get("template_type", "nabors")
            p_template = st.selectbox(
                "Estructura Base de PDF:",
                options=_tpl_opts,
                index=_tpl_opts.index(_curr_tpl) if _curr_tpl in _tpl_opts else 0
            )
            p_calc = st.selectbox(
                "Modalidad de Cálculo de Tarifas:",
                options=["diario", "semanal", "mensual", "fijo"],
                index=["diario", "semanal", "mensual", "fijo"].index(target_prof_data.get("calc_mode", "diario"))
            )
            p_desc = st.text_area("Descripción de la Plantilla:", value=target_prof_data.get("description", ""))

            st.markdown("##### Columnas a Renderizar en el Certificado")
            st.caption("Elegí los campos estándar o agregá nuevas filas para crear columnas personalizadas eligiendo su tipo de dato (Texto, Número, Moneda, Fecha).")
            preset_fields = {
                "EQUIPO": {"key": "equipo", "title": "EQUIPO", "visible": True, "width_ratio": 3.0, "align": "LEFT", "data_type": "texto"},
                "MARCA": {"key": "marca", "title": "MARCA", "visible": True, "width_ratio": 1.1, "align": "CENTER", "data_type": "texto"},
                "MODELO": {"key": "modelo", "title": "MODELO", "visible": True, "width_ratio": 1.2, "align": "CENTER", "data_type": "texto"},
                "INTERNO": {"key": "interno", "title": "INTERNO", "visible": True, "width_ratio": 1.0, "align": "CENTER", "data_type": "texto"},
                "INICIO": {"key": "inicio", "title": "INICIO", "visible": True, "width_ratio": 1.1, "align": "CENTER", "data_type": "fecha"},
                "FIN": {"key": "fin", "title": "FIN", "visible": True, "width_ratio": 1.1, "align": "CENTER", "data_type": "fecha"},
                "DÍAS ALQ": {"key": "dias_alq", "title": "DÍAS ALQ", "visible": True, "width_ratio": 1.0, "align": "CENTER", "data_type": "numero"},
                "CANT EQUIPOS": {"key": "cant_equipos", "title": "CANT EQUIPOS", "visible": True, "width_ratio": 1.0, "align": "CENTER", "data_type": "numero"},
                "TARIFA": {"key": "tarifa", "title": "TARIFA", "visible": True, "width_ratio": 1.3, "align": "RIGHT", "data_type": "moneda"},
                "PRECIO UNITARIO": {"key": "precio_unitario", "title": "PRECIO UNITARIO", "visible": True, "width_ratio": 1.3, "align": "RIGHT", "data_type": "moneda"},
                "TOTAL": {"key": "total", "title": "TOTAL", "visible": True, "width_ratio": 1.4, "align": "RIGHT", "data_type": "moneda"},
                "POZO / LOCACIÓN": {"key": "pozo", "title": "POZO / LOCACIÓN", "visible": True, "width_ratio": 1.5, "align": "LEFT", "data_type": "texto"},
                "OBSERVACIONES": {"key": "observaciones", "title": "OBSERVACIONES", "visible": True, "width_ratio": 1.8, "align": "LEFT", "data_type": "texto"},
            }
            add_presets = st.multiselect(
                "➕ Agregar campos estándar rápidamente (se suman al guardar):",
                options=list(preset_fields.keys()),
                default=[]
            )

            cols_df = pd.DataFrame(target_prof_data.get("columns", []))
            if "visible" not in cols_df.columns:
                cols_df["visible"] = True
            else:
                cols_df["visible"] = cols_df["visible"].fillna(True).astype(bool)
            if "data_type" not in cols_df.columns:
                cols_df["data_type"] = cols_df.get("title", pd.Series(dtype=str)).apply(
                    lambda t: "moneda" if any(k in str(t).upper() for k in ["TARIFA", "PRECIO", "TOTAL", "USD", "IMPORTE"]) else (
                        "fecha" if any(k in str(t).upper() for k in ["INICIO", "FIN", "FECHA"]) else (
                            "numero" if any(k in str(t).upper() for k in ["CANT", "DIA", "DÍA", "HS", "HORA"]) else "texto"
                        )
                    )
                )
            edited_cols_df = st.data_editor(
                cols_df,
                num_rows="dynamic",
                use_container_width=True,
                column_config={
                    "key": st.column_config.TextColumn("Clave Interna (ej: precio)", required=False),
                    "title": st.column_config.TextColumn("Título de Columna en PDF", required=True),
                    "data_type": st.column_config.SelectboxColumn("Tipo de Dato", options=["texto", "numero", "moneda", "fecha", "booleano"], default="texto"),
                    "visible": st.column_config.CheckboxColumn("Visible", default=True),
                    "align": st.column_config.SelectboxColumn("Alineación", options=["LEFT", "CENTER", "RIGHT"], default="CENTER"),
                    "width_ratio": st.column_config.NumberColumn("Proporción de Ancho", min_value=0.5, max_value=10.0, step=0.1, default=1.2)
                }
            )

            if st.form_submit_button("💾 Guardar Cambios en el Perfil", type="primary"):
                target_prof_data["name"] = p_name
                target_prof_data["template_type"] = p_template
                target_prof_data["calc_mode"] = p_calc
                target_prof_data["description"] = p_desc
                new_cols = []
                seen_titles = set()
                for row_c in edited_cols_df.to_dict(orient="records"):
                    t_clean = str(row_c.get("title") or "").strip()
                    if not t_clean or t_clean.lower() == "nan":
                        continue
                    k_clean = str(row_c.get("key") or "").strip()
                    if not k_clean or k_clean.lower() == "nan":
                        k_clean = t_clean.lower().replace(" ", "_")
                    row_c["title"] = t_clean
                    row_c["key"] = k_clean
                    row_c["visible"] = bool(row_c.get("visible", True))
                    row_c["data_type"] = str(row_c.get("data_type") or "texto")
                    row_c["align"] = str(row_c.get("align") or ("RIGHT" if row_c["data_type"] == "moneda" else "CENTER"))
                    row_c["width_ratio"] = float(row_c.get("width_ratio") or 1.2)
                    new_cols.append(row_c)
                    seen_titles.add(t_clean.upper())
                for pf_name in add_presets:
                    if pf_name.upper() not in seen_titles:
                        new_cols.append(dict(preset_fields[pf_name]))
                        seen_titles.add(pf_name.upper())
                target_prof_data["columns"] = new_cols
                if p_custom_id:
                    target_prof_data["id"] = p_custom_id
                saved_id = pm.save_profile(target_prof_data)
                st.session_state["cf_creating_new_profile"] = False
                st.success(f"✅ Modelo '{saved_id}' guardado correctamente.")
                st.rerun()

# ==========================================
# TAB 7: MANUAL DE USUARIO
# ==========================================
with tab_ayuda:
    st.markdown("""
    ### 📖 Guía de Operación y Preguntas Frecuentes

    #### 1. Formato de Fechas
    - El sistema sólo trabaja con fechas en formato latino `DD/MM/AAAA`. Los horarios (`00:00:00`) se remueven de forma automática.

    #### 2. Recorte de Hoja y Cuadro
    - Todos los certificados PDF se recortan automáticamente al terminar la firma y el logotipo, evitando espacios en blanco innecesarios.

    #### 3. Emisión Masiva (Bulk)
    - En la solapa **'Generación Masiva (Bulk)'** puedes descargar la plantilla oficial, cargar varios certificados en una sola planilla, y descargar un archivo `.ZIP` consolidado con un solo clic.

    #### 4. Gestión de Clientes y Correlativos
    - Al emitir un certificado, el sistema actualiza automáticamente el índice correlativo del cliente para sugerir el número siguiente en la próxima emisión.
    """)

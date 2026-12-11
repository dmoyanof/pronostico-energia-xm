"""
FASE 5 - REPORTE DE NEGOCIO (Streamlit): "¿Cuánta energía va a consumir Colombia
la próxima semana y cuánto dinero vale pronosticarla bien?"

Lee archivos ya procesados (Parquet + JSON), NO se conecta a InfluxDB. Así funciona
igual en tu Mac y publicado en Streamlit Community Cloud, que no puede ver tu Docker.

Cómo correrlo (desde la carpeta del proyecto):
    streamlit run app/streamlit_app.py
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

RAIZ = Path(__file__).resolve().parent.parent   # carpeta del proyecto
ZONA = "America/Bogota"

# Paleta de la guía UI (alto contraste sobre fondo oscuro). Cada color = una entidad,
# siempre la misma en todos los gráficos: cian = demanda real, ámbar = pronóstico/modelo,
# violeta = precio de bolsa, rosa = precio de escasez, esmeralda = embalses, gris = línea base.
CIAN, AMBAR, ESMERALDA = "#06B6D4", "#F59E0B", "#10B981"
VIOLETA, ROSA, GRIS = "#A78BFA", "#F43F5E", "#64748B"
TEXTO, TEXTO_2, TARJETA = "#F1F5F9", "#94A3B8", "#111827"
VERDE, ROJO = ESMERALDA, ROSA
PLOTLY_CONFIG = {"displayModeBar": False}   # oculta la barra de herramientas de Plotly

st.set_page_config(page_title="Reporte · Demanda eléctrica Colombia", page_icon="⚡",
                   layout="wide", initial_sidebar_state="collapsed")

# ---------------------------------------------------------------------------
# Estilos (guía UI): fuentes, glassmorphism, tarjetas KPI y limpieza de Streamlit.
# Todo el CSS vive aquí; el contenido del reporte no cambia.
# ---------------------------------------------------------------------------
CSS = f"""
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap');
  /* 1) Limpieza: sin menú, encabezado ni pie de Streamlit */
  #MainMenu, header, footer {{ visibility: hidden; height: 0; }}
  [data-testid="stSidebarCollapsedControl"], [data-testid="collapsedControl"] {{ display: none; }}

  /* 2) Tipografía: Plus Jakarta Sans para texto, JetBrains Mono para cifras */
  html, body, [class*="css"], .stMarkdown, p, li, label, h1, h2, h3, h4 {{
      font-family: 'Plus Jakarta Sans', sans-serif !important; }}
  .num, .kpi .valor, .chip {{ font-family: 'JetBrains Mono', monospace !important;
      font-variant-numeric: tabular-nums; }}

  /* 3) Fondo con brillos suaves para que el vidrio se note */
  .stApp {{ background:
      radial-gradient(900px 500px at 10% -10%, rgba(6,182,212,.10), transparent 60%),
      radial-gradient(800px 500px at 95% 10%, rgba(16,185,129,.08), transparent 60%),
      radial-gradient(700px 500px at 50% 110%, rgba(245,158,11,.06), transparent 60%),
      #0B0F19; }}
  .block-container {{ padding-top: 1.6rem; padding-bottom: 2rem; max-width: 1440px; }}

  /* 4) Glassmorphism: tarjetas y contenedores */
  .vidrio, .kpi, .lectura, div[data-testid="stVerticalBlockBorderWrapper"] {{
      background: rgba(17,24,39,.72) !important;   /* #111827 translúcido */
      border: 1px solid rgba(255,255,255,0.08) !important; border-radius: 16px !important;
      box-shadow: 0 8px 32px rgba(0,0,0,.35), inset 0 1px 0 rgba(255,255,255,.04);
      backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px); }}
  div[data-testid="stVerticalBlockBorderWrapper"] {{ padding: .4rem .3rem; transition: border-color .2s; }}
  div[data-testid="stVerticalBlockBorderWrapper"]:hover {{ border-color: rgba(6,182,212,.30) !important; }}

  /* Encabezado */
  .encabezado {{ display:flex; justify-content:space-between; align-items:center; gap:1rem;
                 margin-bottom:1.4rem; }}
  .encabezado .kicker {{ color:{CIAN}; font-size:.78rem; font-weight:700; letter-spacing:.14em;
                         text-transform:uppercase; margin:0 0 .35rem 0; }}
  .encabezado h1 {{ font-size:2.15rem; font-weight:800; letter-spacing:-0.03em; margin:0; line-height:1.15;
      background:linear-gradient(90deg,#F1F5F9 0%,#A5F3FC 55%,#6EE7B7 100%);
      -webkit-background-clip:text; background-clip:text; color:transparent; }}
  .encabezado .bajada {{ color:{TEXTO_2}; margin:.45rem 0 0 0; font-size:.95rem; }}
  .chip {{ background:rgba(16,185,129,.10); color:#6EE7B7; border:1px solid rgba(16,185,129,.30);
           border-radius:999px; padding:.45rem .9rem; font-size:.76rem; white-space:nowrap; }}
  .chip::before {{ content:"●"; margin-right:.45rem; animation: latido 2s infinite; }}
  @keyframes latido {{ 0%,100% {{ opacity:1; }} 50% {{ opacity:.3; }} }}

  /* Tarjetas KPI */
  .kpi {{ padding:1.05rem 1.15rem; height:100%; position:relative; overflow:hidden; }}
  .kpi::after {{ content:""; position:absolute; right:-40px; top:-40px; width:120px; height:120px;
                 border-radius:50%; background:var(--acento); opacity:.10; filter:blur(10px); }}
  .kpi .etiqueta {{ color:{TEXTO_2}; font-size:.72rem; font-weight:600; text-transform:uppercase;
                    letter-spacing:.08em; display:flex; align-items:center; gap:.45rem; }}
  .kpi .etiqueta::before {{ content:""; width:8px; height:8px; border-radius:50%; background:var(--acento);
                            box-shadow:0 0 10px var(--acento); }}
  .kpi .valor {{ color:{TEXTO}; font-size:1.85rem; font-weight:700; margin:.4rem 0 .15rem 0; letter-spacing:-0.02em; }}
  .kpi .valor small {{ white-space:nowrap; font-family:'Plus Jakarta Sans',sans-serif; font-size:.82rem; font-weight:500; color:{TEXTO_2}; }}
  .kpi .nota {{ font-size:.78rem; color:{TEXTO_2}; }}
  .sube {{ color:#FB7185; font-family:'JetBrains Mono',monospace; }}
  .baja {{ color:#34D399; font-family:'JetBrains Mono',monospace; }}
  .neutro {{ color:{TEXTO_2}; }}

  /* Lectura de negocio */
  .lectura {{ padding:1.2rem 1.3rem; height:100%; }}
  .lectura h4 {{ margin:0 0 .8rem 0; font-size:1rem; font-weight:700; }}
  .lectura ul {{ padding-left:0; list-style:none; margin:0; }}
  .lectura li {{ margin-bottom:.7rem; color:#CBD5E1; font-size:.9rem; line-height:1.45;
                 padding-left:1rem; border-left:2px solid rgba(6,182,212,.35); }}
  .lectura b {{ color:#fff; }}

  /* Títulos de panel */
  .titulo-panel {{ font-weight:700; font-size:1.02rem; margin:0; color:{TEXTO}; }}
  .stMarkdown p.sub-panel, p.sub-panel {{ color:{TEXTO_2} !important; font-size:.82rem !important;
      line-height:1.45; margin:.15rem 0 .5rem 0; }}
  .stMarkdown p.titulo-panel {{ font-size:1.02rem !important; }}

  /* Controles: slider y expander con el mismo vidrio */
  [data-testid="stExpander"] details {{ background: rgba(17,24,39,.72); border:1px solid rgba(255,255,255,0.08);
      border-radius:16px; }}
  .stSlider [data-baseweb="slider"] div[role="slider"] {{ box-shadow:0 0 0 4px rgba(16,185,129,.25); }}
"""
# OJO: en st.markdown una línea en blanco "corta" el bloque HTML y el resto del CSS
# aparece como texto en la página. Por eso quitamos las líneas vacías antes de inyectarlo.
st.markdown("<style>" + "\n".join(l for l in CSS.splitlines() if l.strip()) + "</style>",
            unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Datos (se leen una vez y quedan en caché)
# ---------------------------------------------------------------------------
@st.cache_data
def cargar():
    horario = pd.read_parquet(RAIZ / "data/clean/mercado_horario.parquet")
    diario = pd.read_parquet(RAIZ / "data/clean/sistema_diario.parquet")
    pron = pd.read_parquet(RAIZ / "data/clean/pronostico_horario.parquet")
    metricas = json.loads((RAIZ / "modelo/metricas.json").read_text())
    return horario, diario, pron, metricas


horario, diario, pron, metricas = cargar()
ultimo = horario.index.max()
backtest = pron[pron["tipo"] == "backtest"]
bt_modelo = backtest.loc[backtest["modelo"] == "gradient_boosting", "demanda_mwh"]
bt_base = backtest.loc[backtest["modelo"] == "linea_base", "demanda_mwh"]
futuro = pron.loc[pron["tipo"] == "futuro", "demanda_mwh"]
real_bt = horario.loc[bt_modelo.index, "demanda_mwh"]
m_mod = metricas["metricas"]["modelo_gradient_boosting"]
m_base = metricas["metricas"]["linea_base_semana_pasada"]

# Banda de incertidumbre: en el backtest, ¿entre qué rangos cayó real/pronóstico el 80 % de las veces?
ratio = real_bt / bt_modelo
q10, q90 = ratio.quantile(0.10), ratio.quantile(0.90)


def ventana(fin, dias):
    return horario.loc[(horario.index > fin - pd.Timedelta(days=dias)) & (horario.index <= fin)]


ult30 = ventana(ultimo, 30)
ant30 = ventana(ultimo - pd.Timedelta(days=364), 30)  # mismo período hace 52 semanas


def delta(actual, anterior):
    return (actual / anterior - 1) * 100


def kpi(col, etiqueta, valor, unidad, nota, acento):
    col.markdown(f"""<div class="kpi" style="--acento:{acento}">
        <div class="etiqueta">{etiqueta}</div>
        <div class="valor">{valor} <small>{unidad}</small></div>
        <div class="nota">{nota}</div></div>""", unsafe_allow_html=True)


def flecha(pct, invertir=False):
    clase = "neutro" if abs(pct) < 1 else (("baja" if invertir else "sube") if pct > 0 else
                                            ("sube" if invertir else "baja"))
    return f'<span class="{clase}">{"▲" if pct > 0 else "▼"} {fmt(abs(pct), 1)} %</span>'


def estilo(fig, alto=340, leyenda=True):
    """Plotly limpio: fondo transparente, rejilla tenue, una sola escala Y."""
    fig.update_layout(
        height=alto, margin=dict(l=8, r=8, t=8, b=8), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", font=dict(color=TEXTO_2, size=12), hovermode="x unified",
        font_family="Plus Jakarta Sans, sans-serif",
        hoverlabel=dict(bgcolor="#111827", bordercolor="rgba(255,255,255,.15)", font_color=TEXTO,
                        font_family="JetBrains Mono, monospace"),
        showlegend=leyenda, legend=dict(orientation="h", y=1.1, x=0, bgcolor="rgba(0,0,0,0)",
                                        font=dict(color=TEXTO_2, size=11)))
    # Sin rejilla vertical; la horizontal, casi invisible (solo como guía de lectura)
    fig.update_xaxes(showgrid=False, showline=False, ticks="", tickfont=dict(color=TEXTO_2))
    fig.update_yaxes(showgrid=True, gridcolor="rgba(255,255,255,.05)", zeroline=False, showline=False,
                     ticks="", tickfont=dict(family="JetBrains Mono, monospace", color=TEXTO_2, size=11),
                     title_font=dict(size=11, color=TEXTO_2))
    return fig


def fmt(x, dec=0):
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")  # formato colombiano


# ---------------------------------------------------------------------------
# Encabezado
# ---------------------------------------------------------------------------
st.markdown(f"""<div class="encabezado"><div>
  <p class="kicker">⚡ Reporte de negocio · Mercado eléctrico XM</p>
  <h1>Demanda eléctrica de Colombia: pronóstico y valor de negocio</h1>
  <p class="bajada">Datos oficiales de XM · Modelo de pronóstico a 7 días · Cifras en pesos colombianos</p></div>
  <span class="chip">Datos reales hasta {ultimo:%d-%m-%Y} · Pronóstico hasta {futuro.index.max():%d-%m-%Y}</span>
</div>""", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Barra lateral: el simulador de negocio
# ---------------------------------------------------------------------------
# El control del simulador está en una tarjeta más abajo (la guía UI deja la barra lateral
# cerrada). Streamlit guarda su valor en session_state, así que aquí ya podemos leerlo.
participacion = st.session_state.get("participacion", 5)
# ¿Cuántos MWh de error se ahorran con el modelo? (backtest, todo el país)
mwh_ahorrados_8sem = ((bt_base - real_bt).abs().sum() - (bt_modelo - real_bt).abs().sum())
# Ahorro en las semanas de prueba, valorado al precio de bolsa de ESAS horas (fue un período caro)
ahorro_8sem = (m_base["costo_error_MCOP"] - m_mod["costo_error_MCOP"]) * participacion / 100
# Ahorro anual más honesto: MWh ahorrados llevados a un año × precio PROMEDIO de los 2 años de datos
# (un año barato, 2025, y uno caro, 2026), en vez de suponer que todo el año tendrá precios de El Niño.
precio_ref = horario["precio_cop_kwh"].mean()
mwh_anual = mwh_ahorrados_8sem * 52 / metricas["semanas_prueba"]
ahorro_anual = mwh_anual * participacion / 100 * precio_ref * 1000 / 1e6   # COP/kWh×1000 = COP/MWh → M COP

# ---------------------------------------------------------------------------
# Fila de KPIs
# ---------------------------------------------------------------------------
c = st.columns(5)
d_dem = delta(ult30["demanda_mwh"].mean(), ant30["demanda_mwh"].mean())
d_pre = delta(ult30["precio_cop_kwh"].mean(), ant30["precio_cop_kwh"].mean())
kpi(c[0], "Demanda promedio · 30 días", fmt(ult30["demanda_mwh"].mean()), "MWh/h",
    f"{flecha(d_dem)} vs. hace un año", CIAN)
kpi(c[1], "Precio de bolsa · 30 días", fmt(ult30["precio_cop_kwh"].mean()), "COP/kWh",
    f"{flecha(d_pre)} vs. hace un año", VIOLETA)
kpi(c[2], "Costo en bolsa · 30 días", fmt(ult30["costo_bolsa_mcop"].sum() / 1e3), "mil M COP",
    "Si toda la demanda se pagara a precio de bolsa", VIOLETA)
kpi(c[3], "Error del modelo (MAPE)", fmt(m_mod["MAPE_pct"], 1), "%",
    f'Línea base: {fmt(m_base["MAPE_pct"], 1)} % · <span class="baja">'
    f'{(1 - m_mod["MAPE_pct"] / m_base["MAPE_pct"]) * 100:.0f} % menos error</span>', AMBAR)
kpi(c[4], f"Ahorro anual estimado · {participacion} % del mercado", fmt(ahorro_anual), "M COP",
    f"Al precio promedio de 2 años ({fmt(precio_ref)} COP/kWh) · {fmt(ahorro_8sem)} M COP "
    f"en las {metricas['semanas_prueba']} semanas de prueba", VERDE)

# ---------------------------------------------------------------------------
# Simulador de negocio (antes en la barra lateral): mueve la tarjeta "Ahorro anual"
# ---------------------------------------------------------------------------
st.write("")
with st.container(border=True):
    t, ctrl = st.columns([1.3, 2], vertical_alignment="center")
    t.markdown('<p class="titulo-panel">🧮 Simulador de Negocio para Gran Comercializador</p>'
               '<p class="sub-panel">Mueve el tamaño de la comercializadora (su % del mercado) y mira en la '
               'tarjeta <b>Ahorro anual estimado</b> cuánto ahorraría al año usando este modelo en vez de '
               '"repetir la semana pasada".</p>', unsafe_allow_html=True)
    ctrl.slider("Participación del comercializador en el mercado (%)", 1, 30, 5, key="participacion")
    ctrl.markdown(
        '<p class="sub-panel"><b>Léelo como orden de magnitud, no como promesa.</b> '
        '① Suponemos que todo el error se compra o vende en bolsa; en la realidad buena parte se cubre '
        'con contratos. ② La comparación es contra un método ingenuo; una empresa grande ya pronostica '
        'mejor, así que su ahorro real sería menor. ③ Usamos el precio promedio de los 2 años de datos: con los '
        'precios altos de El Niño el ahorro sube, y en años de lluvia baja.</p>', unsafe_allow_html=True)

st.write("")

# ---------------------------------------------------------------------------
# Bento 1: pronóstico (grande) + lectura de negocio (lateral)
# ---------------------------------------------------------------------------
izq, der = st.columns([2.2, 1])
with izq:
    with st.container(border=True):
        st.markdown('<p class="titulo-panel">Próxima semana: demanda pronosticada hora a hora</p>'
                    '<p class="sub-panel">Últimas 2 semanas reales + 7 días de pronóstico. '
                    'La banda muestra dónde cayó el 80 % de los valores reales en la prueba.</p>',
                    unsafe_allow_html=True)
        reciente = horario.loc[horario.index > ultimo - pd.Timedelta(days=14), "demanda_mwh"]
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=futuro.index, y=futuro * q90, line=dict(width=0), showlegend=False,
                                 hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=futuro.index, y=futuro * q10, fill="tonexty", line=dict(width=0),
                                 fillcolor="rgba(245,158,11,.16)", name="Rango probable (80 %)",
                                 hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=reciente.index, y=reciente, name="Real", line=dict(color=CIAN, width=2),
                                 hovertemplate="%{y:,.0f} MWh"))
        fig.add_trace(go.Scatter(x=futuro.index, y=futuro, name="Pronóstico",
                                 line=dict(color=AMBAR, width=2, dash="dot"), hovertemplate="%{y:,.0f} MWh"))
        fig.add_vline(x=ultimo, line=dict(color=GRIS, width=1, dash="dash"))
        fig.add_annotation(x=ultimo, y=1, yref="paper", text="hoy (último dato)", showarrow=False,
                           xanchor="right", font=dict(color=TEXTO_2, size=11))
        fig.update_yaxes(title_text="MWh por hora")
        st.plotly_chart(estilo(fig, 360), width="stretch", config=PLOTLY_CONFIG)

with der:
    diario_fut = futuro.groupby(futuro.index.date).mean()
    dia_max, dia_min = diario_fut.idxmax(), diario_fut.idxmin()
    sobre = int(ult30["sobre_escasez"].sum())
    dias_es = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    st.markdown(f"""<div class="lectura"><h4>📌 Lectura de negocio</h4><ul>
      <li>La demanda de los últimos 30 días está <b>{'+' if d_dem > 0 else '−'}{fmt(abs(d_dem), 1)} %</b> frente a hace un año:
          el país consume más cada año, y el modelo trabaja en términos relativos para no subestimarla.</li>
      <li>El precio de bolsa está <b>{'+' if d_pre > 0 else '−'}{fmt(abs(d_pre))} %</b> frente a hace un año. La demanda explica poco
          (correlación ≈ 0,4): el precio lo mueven la hidrología esperada (El Niño) y las ofertas.</li>
      <li><b>{sobre} horas</b> en 30 días con precio de bolsa sobre el precio de escasez.</li>
      <li>Día de mayor demanda esperada: <b>{dias_es[dia_max.weekday()]} {dia_max:%d}</b>
          ({fmt(diario_fut.max())} MWh/h). Menor: <b>{dias_es[dia_min.weekday()]} {dia_min:%d}</b>.</li>
      <li>Pronosticar con el modelo en vez de "igual que la semana pasada" reduce el error
          <b>{(1 - m_mod['MAPE_pct'] / m_base['MAPE_pct']) * 100:.0f} %</b>.</li>
    </ul></div>""", unsafe_allow_html=True)

st.write("")

# ---------------------------------------------------------------------------
# Bento 2: ¿por qué confiar en el modelo? (backtest) + error por día de la semana
# ---------------------------------------------------------------------------
a, b = st.columns([1.6, 1])
with a:
    with st.container(border=True):
        st.markdown(f'<p class="titulo-panel">Prueba a ciegas: {metricas["semanas_prueba"]} semanas que el '
                    'modelo nunca vio</p><p class="sub-panel">Promedio diario. El modelo (naranja) sigue a la '
                    'realidad más de cerca que la línea base "igual que la semana pasada" (gris).</p>',
                    unsafe_allow_html=True)
        dia = lambda s: s.groupby(s.index.normalize()).mean()  # noqa: E731
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=dia(real_bt).index, y=dia(real_bt), name="Real",
                                 line=dict(color=CIAN, width=2), hovertemplate="%{y:,.0f}"))
        fig.add_trace(go.Scatter(x=dia(bt_base).index, y=dia(bt_base), name="Línea base",
                                 line=dict(color=GRIS, width=2, dash="dash"), hovertemplate="%{y:,.0f}"))
        fig.add_trace(go.Scatter(x=dia(bt_modelo).index, y=dia(bt_modelo), name="Modelo",
                                 line=dict(color=AMBAR, width=2), hovertemplate="%{y:,.0f}"))
        fig.update_yaxes(title_text="MWh por hora (promedio del día)")
        st.plotly_chart(estilo(fig, 330), width="stretch", config=PLOTLY_CONFIG)

with b:
    with st.container(border=True):
        st.markdown('<p class="titulo-panel">Error por día de la semana</p>'
                    '<p class="sub-panel">MAPE en la prueba: dónde se equivoca más cada método.</p>',
                    unsafe_allow_html=True)
        nombres = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
        e_mod = ((bt_modelo - real_bt).abs() / real_bt * 100).groupby(real_bt.index.dayofweek).mean()
        e_base = ((bt_base - real_bt).abs() / real_bt * 100).groupby(real_bt.index.dayofweek).mean()
        fig = go.Figure()
        fig.add_trace(go.Bar(x=nombres, y=e_base.values, name="Línea base", marker_color=GRIS,
                             hovertemplate="%{y:.1f} %"))
        fig.add_trace(go.Bar(x=nombres, y=e_mod.values, name="Modelo", marker_color=AMBAR,
                             hovertemplate="%{y:.1f} %"))
        fig.update_layout(barmode="group", bargap=0.3, bargroupgap=0.08)
        fig.update_traces(marker_line_width=0)
        fig.update_yaxes(title_text="Error promedio (%)", ticksuffix=" %")
        st.plotly_chart(estilo(fig, 330), width="stretch", config=PLOTLY_CONFIG)

st.write("")

# ---------------------------------------------------------------------------
# Bento 3: el contexto del precio (sin doble eje: perfil indexado + dos gráficos apilados)
# ---------------------------------------------------------------------------
a, b = st.columns([1, 1.6])
with a:
    with st.container(border=True):
        st.markdown('<p class="titulo-panel">Un día típico: demanda vs. precio</p>'
                    '<p class="sub-panel">Cada hora como % del promedio del día (100 = promedio). '
                    'El precio se dispara al anochecer y cae al mediodía por la energía solar.</p>',
                    unsafe_allow_html=True)
        perfil = horario.groupby(horario.index.hour)[["demanda_mwh", "precio_cop_kwh"]].mean()
        perfil = perfil / perfil.mean() * 100
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=perfil.index, y=perfil["demanda_mwh"], name="Demanda",
                                 line=dict(color=CIAN, width=2), hovertemplate="%{y:.0f}"))
        fig.add_trace(go.Scatter(x=perfil.index, y=perfil["precio_cop_kwh"], name="Precio de bolsa",
                                 line=dict(color=VIOLETA, width=2), hovertemplate="%{y:.0f}"))
        fig.add_hline(y=100, line=dict(color=GRIS, width=1, dash="dot"))
        fig.update_xaxes(title_text="Hora del día", dtick=3)
        st.plotly_chart(estilo(fig, 330), width="stretch", config=PLOTLY_CONFIG)

with b:
    with st.container(border=True):
        st.markdown('<p class="titulo-panel">Precio de bolsa y embalses, mes a mes</p>'
                    '<p class="sub-panel">El precio se duplicó en 2026 con los embalses todavía altos: '
                    'el mercado reacciona a la sequía esperada, no al agua de hoy.</p>',
                    unsafe_allow_html=True)
        mes_p = horario[["precio_cop_kwh", "precio_escasez_cop_kwh"]].resample("MS").mean()
        mes_e = diario["embalses_pct"].resample("MS").mean()
        g1, g2 = st.columns(2)
        fig = go.Figure()
        fig.add_trace(go.Bar(x=mes_p.index, y=mes_p["precio_cop_kwh"], name="Precio de bolsa",
                             marker_color=VIOLETA, marker_line_width=0, hovertemplate="%{y:,.0f} COP/kWh"))
        fig.add_trace(go.Scatter(x=mes_p.index, y=mes_p["precio_escasez_cop_kwh"], name="Precio de escasez",
                                 line=dict(color=ROJO, width=2, dash="dash"), hovertemplate="%{y:,.0f}"))
        fig.update_yaxes(title_text="COP/kWh")
        g1.plotly_chart(estilo(fig, 300), width="stretch", config=PLOTLY_CONFIG)
        fig = go.Figure()
        fig.add_trace(go.Bar(x=mes_e.index, y=mes_e, name="Embalses", marker_color=ESMERALDA,
                             marker_line_width=0, hovertemplate="%{y:.1f} %"))
        fig.update_yaxes(title_text="Nivel de embalses (%)", range=[0, 100], ticksuffix=" %")
        g2.plotly_chart(estilo(fig, 300, leyenda=False), width="stretch", config=PLOTLY_CONFIG)

# ---------------------------------------------------------------------------
# Tabla y descarga (vista accesible de los datos del pronóstico)
# ---------------------------------------------------------------------------
with st.expander("📋 Ver el pronóstico en tabla y descargarlo"):
    tabla = pd.DataFrame({"Pronóstico (MWh/h)": futuro.round(0),
                          "Mínimo probable": (futuro * q10).round(0),
                          "Máximo probable": (futuro * q90).round(0)})
    tabla.index = tabla.index.tz_localize(None)
    tabla.index.name = "Hora (Colombia)"
    st.dataframe(tabla, width="stretch", height=300)
    st.download_button("Descargar CSV", tabla.to_csv().encode("utf-8"), "pronostico_demanda_xm.csv", "text/csv")

st.caption("Fuente: XM S.A. E.S.P. (API pública, pydataxm). Modelo: Gradient Boosting sobre demanda relativa "
           "a la semana anterior, validado contra la línea base 'misma hora de la semana pasada'. "
           "Proyecto de portafolio · no constituye asesoría comercial.")

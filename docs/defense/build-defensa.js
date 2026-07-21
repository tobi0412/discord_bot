/**
 * Defensa final — Sistemas Multiagente (ITBA)
 * Deck autocontenido: sin referencias a archivos/ADRs/docs externos.
 */
const pptxgen = require("pptxgenjs");

const C = {
  navy: "0B1F3A",
  navyMid: "163A5F",
  ice: "E8F1FA",
  white: "FFFFFF",
  ink: "1A2332",
  muted: "5A6A7A",
  accent: "2A9D8F",
  accentDark: "1F7A6E",
  warn: "E76F51",
  soft: "F4F7FB",
  card: "FFFFFF",
  line: "D0DCE8",
  discord: "5865F2",
};

const FONT = "Calibri";
const FONT_TITLE = "Cambria";

function shadowSoft() {
  return { type: "outer", color: "0B1F3A", blur: 8, offset: 2, opacity: 0.12 };
}

function addFooter(slide, n, total) {
  slide.addText("ITBA · Sistemas Multiagente · Defensa final", {
    x: 0.5,
    y: 5.28,
    w: 7.5,
    h: 0.25,
    fontSize: 10,
    fontFace: FONT,
    color: C.muted,
    margin: 0,
  });
  slide.addText(`${n} / ${total}`, {
    x: 8.5,
    y: 5.28,
    w: 1.0,
    h: 0.25,
    fontSize: 10,
    fontFace: FONT,
    color: C.muted,
    align: "right",
    margin: 0,
  });
}

function sectionBar(slide, title) {
  slide.addShape('rect', {
    x: 0,
    y: 0,
    w: 10,
    h: 0.72,
    fill: { color: C.navy },
  });
  slide.addText(title, {
    x: 0.5,
    y: 0.18,
    w: 9,
    h: 0.4,
    fontSize: 22,
    fontFace: FONT_TITLE,
    bold: true,
    color: C.white,
    margin: 0,
  });
}

function card(slide, x, y, w, h, opts = {}) {
  slide.addShape('roundRect', {
    x,
    y,
    w,
    h,
    fill: { color: opts.fill || C.card },
    shadow: shadowSoft(),
    rectRadius: 0.08,
  });
}

function bulletBlock(slide, x, y, w, items, opts = {}) {
  const size = opts.size || 13;
  const color = opts.color || C.ink;
  slide.addText(
    items.map((t, i) => ({
      text: t,
      options: {
        bullet: true,
        breakLine: i < items.length - 1,
        paraSpaceAfter: opts.gap ?? 4,
      },
    })),
    {
      x,
      y,
      w,
      h: opts.h || 4,
      fontSize: size,
      fontFace: FONT,
      color,
      margin: 0,
      valign: "top",
    }
  );
}

function softBg(slide) {
  slide.addShape("rect", {
    x: 0,
    y: 0,
    w: 10,
    h: 5.625,
    fill: { color: C.soft },
  });
}

/** Horizontal node chain for agent graphs. */
/** Horizontal node chain for agent graphs. Content inset is owned by the caller (x/w). */
function agentGraphStrip(slide, x, y, w, title, pattern, nodes, note) {
  slide.addText(title, {
    x,
    y,
    w,
    h: 0.28,
    fontSize: 14,
    bold: true,
    fontFace: FONT,
    color: C.navy,
    margin: 0,
  });
  slide.addText(pattern, {
    x,
    y: y + 0.28,
    w,
    h: 0.22,
    fontSize: 11,
    italic: true,
    fontFace: FONT,
    color: C.muted,
    margin: 0,
  });
  const n = nodes.length;
  const gap = 0.1;
  const arrowW = 0.16;
  const usable = w - (n - 1) * (gap + arrowW);
  const nw = Math.min(1.5, usable / n);
  const total = n * nw + (n - 1) * (gap + arrowW);
  let cx = x + Math.max(0, (w - total) / 2);
  const ny = y + 0.55;
  nodes.forEach((label, i) => {
    const fill = i === 0 || i === n - 1 ? C.navyMid : C.navy;
    slide.addShape("roundRect", {
      x: cx,
      y: ny,
      w: nw,
      h: 0.58,
      fill: { color: fill },
      rectRadius: 0.06,
    });
    slide.addText(label, {
      x: cx + 0.05,
      y: ny + 0.08,
      w: nw - 0.1,
      h: 0.52,
      fontSize: label.length > 14 ? 9 : 11,
      bold: true,
      color: C.white,
      align: "center",
      valign: "middle",
      fontFace: FONT,
      margin: 0,
    });
    if (i < n - 1) {
      slide.addText("→", {
        x: cx + nw,
        y: ny + 0.12,
        w: arrowW + gap,
        h: 0.4,
        fontSize: 14,
        color: C.accentDark,
        align: "center",
        margin: 0,
      });
    }
    cx += nw + gap + arrowW;
  });
  if (note) {
    slide.addText(note, {
      x,
      y: ny + 0.7,
      w,
      h: 0.36,
      fontSize: 11,
      fontFace: FONT,
      color: C.ink,
      margin: 0,
    });
  }
}


function addAgentMermaid(slide, opts) {
  const { title, pattern, png, note, n } = opts;
  softBg(slide);
  sectionBar(slide, title);
  slide.addText(pattern, {
    x: 0.5,
    y: 0.9,
    w: 9.0,
    h: 0.3,
    fontSize: 13,
    italic: true,
    fontFace: FONT,
    color: C.muted,
    margin: 0,
  });
  card(slide, 0.3, 1.2, 9.4, 3.55);
  // Fit image inside card with padding
  const maxW = 9.0;
  const maxH = 2.9;
  const [iw, ih] = opts.dims;
  const scale = Math.min(maxW / iw, maxH / ih);
  const w = iw * scale;
  const h = ih * scale;
  const x = 0.3 + (9.4 - w) / 2;
  const y = 1.35 + Math.max(0, (2.95 - h) / 2);
  slide.addImage({ path: png, x, y, w, h });
  slide.addText(note, {
    x: 0.55,
    y: 4.35,
    w: 8.9,
    h: 0.35,
    fontSize: 12,
    fontFace: FONT,
    color: C.ink,
    margin: 0,
  });
  addFooter(slide, n, opts.total);
}

async function main() {
  const pres = new pptxgen();
  pres.defineLayout({ name: "LAYOUT_16x9", width: 10, height: 5.625 });
  pres.layout = "LAYOUT_16x9";
  pres.author = "Equipo · ITBA";
  pres.title = "Asistente multiagente para cursos en Discord";
  pres.subject = "Defensa final — Sistemas Multiagente";

  const TOTAL = 29;

  // ─── 1. Portada ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.navy },
    });
    s.addShape('rect', {
      x: 0,
      y: 4.85,
      w: 10,
      h: 0.775,
      fill: { color: C.navyMid },
    });
    s.addText("INSTITUTO TECNOLÓGICO DE BUENOS AIRES", {
      x: 0.6,
      y: 0.45,
      w: 8.8,
      h: 0.3,
      fontSize: 12,
      fontFace: FONT,
      color: C.ice,
      charSpacing: 2,
      margin: 0,
    });
    s.addText("Asistente multiagente\npara cursos en Discord", {
      x: 0.6,
      y: 1.4,
      w: 8.8,
      h: 1.6,
      fontSize: 36,
      fontFace: FONT_TITLE,
      bold: true,
      color: C.white,
      margin: 0,
    });
    s.addText(
      "Un bot · seis agentes lógicos · varias materias · límites pedagógicos y de privacidad",
      {
        x: 0.6,
        y: 3.2,
        w: 8.8,
        h: 0.4,
        fontSize: 15,
        fontFace: FONT,
        color: C.ice,
        margin: 0,
      }
    );
    s.addText("Sistemas Multiagente  ·  Defensa final  ·  2026", {
      x: 0.6,
      y: 5.05,
      w: 8.8,
      h: 0.35,
      fontSize: 13,
      fontFace: FONT,
      color: C.ice,
      margin: 0,
    });
  }

  // ─── 2. Agenda ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Agenda");
    const blocks = [
      ["01", "Problema y producto", "Contexto, capacidades y límites"],
      ["02", "Discord como ambiente", "Superficies, roles y multi-materia"],
      ["03", "Agentes, grafos e infra", "A1–A6, stores y publicación"],
      ["04", "Turno, privacidad y crisis", "Routing, código y fail closed"],
      ["05", "Demo en vivo", "Recorrido extremo a extremo"],
      ["06", "Cierre", "Preguntas"],
    ];
    blocks.forEach((b, i) => {
      const col = i % 2;
      const row = Math.floor(i / 2);
      const x = 0.5 + col * 4.7;
      const y = 1.05 + row * 1.25;
      card(s, x, y, 4.4, 1.05);
      s.addText(b[0], {
        x: x + 0.2,
        y: y + 0.22,
        w: 0.7,
        h: 0.55,
        fontSize: 22,
        fontFace: FONT_TITLE,
        bold: true,
        color: C.accent,
        margin: 0,
      });
      s.addText(b[1], {
        x: x + 1.0,
        y: y + 0.22,
        w: 3.1,
        h: 0.35,
        fontSize: 16,
        fontFace: FONT,
        bold: true,
        color: C.ink,
        margin: 0,
      });
      s.addText(b[2], {
        x: x + 1.0,
        y: y + 0.55,
        w: 3.1,
        h: 0.3,
        fontSize: 13,
        fontFace: FONT,
        color: C.muted,
        margin: 0,
      });
    });
    addFooter(s, 2, TOTAL);
  }

  // ─── 3. Problema ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "El problema");
    card(s, 0.45, 1.0, 4.5, 3.9);
    s.addText("Hoy en la cursada", {
      x: 0.7,
      y: 1.2,
      w: 4.0,
      h: 0.35,
      fontSize: 16,
      bold: true,
      fontFace: FONT,
      color: C.navy,
      margin: 0,
    });
    bulletBlock(
      s,
      0.7,
      1.7,
      4.0,
      [
        "Discord se usa como chat manual",
        "Consultas repetidas saturan a la cátedra",
        "Mezcla de teoría, código, admin y bienestar",
        "Varias materias / servidores en paralelo",
        "Riesgo de filtrar lo privado a lo público",
      ],
      { h: 3.0, size: 14 }
    );
    card(s, 5.15, 1.0, 4.4, 3.9, { fill: C.navy });
    s.addText("Lo que buscamos", {
      x: 5.4,
      y: 1.2,
      w: 3.9,
      h: 0.35,
      fontSize: 16,
      bold: true,
      fontFace: FONT,
      color: C.white,
      margin: 0,
    });
    bulletBlock(
      s,
      5.4,
      1.7,
      3.9,
      [
        "Asistente inteligente en Discord",
        "Sin reemplazar docentes ni canales oficiales",
        "Especialistas por tipo de necesidad",
        "Aislamiento por materia",
        "Límites pedagógicos, éticos y de privacidad",
      ],
      { h: 3.0, size: 14, color: C.ice }
    );
    addFooter(s, 3, TOTAL);
  }

  // ─── 4. Producto ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Producto: qué hace el sistema");
    const caps = [
      ["Teoría", "Explica, resume, da ejemplos con citas del material"],
      ["Práctica / código", "Desbloquea sin entregar la solución evaluable"],
      ["Autoevaluación", "Quizzes cortos, feedback formativo, no nota"],
      ["Administrativo", "Fechas y reglas publicadas, deriva casos personales"],
      ["Seguimiento", "DM proactivo suave, con opt-out"],
      ["Feedback", "Opinión voluntaria → digest anónimo a docentes"],
      ["Material vivo", "La cátedra actualiza KB y configuración en Discord"],
      ["Crisis", "Escalamiento separado, pausa el seguimiento proactivo"],
    ];
    caps.forEach((c, i) => {
      const col = i % 4;
      const row = Math.floor(i / 4);
      const x = 0.4 + col * 2.35;
      const y = 1.0 + row * 1.95;
      card(s, x, y, 2.2, 1.75);
      s.addShape('roundRect', {
        x: x + 0.15,
        y: y + 0.2,
        w: 0.35,
        h: 0.35,
        fill: { color: C.accent },
        rectRadius: 0.06,
      });
      s.addText(String(i + 1), {
        x: x + 0.15,
        y: y + 0.22,
        w: 0.35,
        h: 0.3,
        fontSize: 12,
        bold: true,
        color: C.white,
        align: "center",
        fontFace: FONT,
        margin: 0,
      });
      s.addText(c[0], {
        x: x + 0.15,
        y: y + 0.65,
        w: 1.9,
        h: 0.35,
        fontSize: 13,
        bold: true,
        fontFace: FONT,
        color: C.navy,
        margin: 0,
      });
      s.addText(c[1], {
        x: x + 0.15,
        y: y + 1.0,
        w: 1.9,
        h: 0.6,
        fontSize: 11,
        fontFace: FONT,
        color: C.muted,
        margin: 0,
      });
    });
    addFooter(s, 4, TOTAL);
  }

  // ─── 5. Límites ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Límites no negociables");
    const limits = [
      "No corrige oficialmente ni pone notas",
      "No da la solución evaluable completa en un solo mensaje",
      "No gestiona trámites ni datos institucionales del caso personal",
      "No reemplaza al docente ni a canales oficiales",
      "No republica contenido de DM en público (salvo transferencia explícita y trazada)",
      "No mezcla materias: cada interacción tiene exactamente un subject_id",
      "Crisis ≠ tutoring ≠ feedback ≠ analytics",
      "Si falla la política de salida, el clasificador de seguridad o el publicador → no publica respuesta substantiva (fail closed)",
    ];
    limits.forEach((t, i) => {
      const y = 0.95 + i * 0.48;
      s.addShape('roundRect', {
        x: 0.45,
        y,
        w: 9.1,
        h: 0.42,
        fill: { color: i % 2 === 0 ? C.white : C.ice },
        rectRadius: 0.05,
      });
      s.addText(t, {
        x: 0.65,
        y: y + 0.08,
        w: 8.7,
        h: 0.28,
        fontSize: 13,
        fontFace: FONT,
        color: C.ink,
        margin: 0,
      });
    });
    addFooter(s, 5, TOTAL);
  }

  // ─── 6. Discord ambiente ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Discord como ambiente (no solo UI)");
    card(s, 0.4, 1.0, 4.6, 3.85);
    s.addText("Sensores", {
      x: 0.6,
      y: 1.2,
      w: 4.2,
      h: 0.35,
      fontSize: 16,
      bold: true,
      fontFace: FONT,
      color: C.accent,
      margin: 0,
    });
    bulletBlock(
      s,
      0.6,
      1.7,
      4.2,
      [
        "Menciones @bot en canal de estudiantes",
        "Mensajes directos (DM)",
        "Slash commands (estudiante / docente)",
        "Adjuntos de texto y bloques de código",
        "Roles y permisos del guild",
        "Join a servidor → provisionamiento",
      ],
      { h: 2.9, size: 13 }
    );
    card(s, 5.2, 1.0, 4.4, 3.85);
    s.addText("Actuadores", {
      x: 5.4,
      y: 1.2,
      w: 4.0,
      h: 0.35,
      fontSize: 16,
      bold: true,
      fontFace: FONT,
      color: C.warn,
      margin: 0,
    });
    bulletBlock(
      s,
      5.4,
      1.7,
      4.0,
      [
        "Respuestas en canal o DM",
        "Embeds de digest docente",
        "Hilos privados de crisis",
        "Mensajes efímeros (previews, confirms)",
        "Botones de confirmación cátedra",
        "Un solo publicador: OutboundDispatcher",
      ],
      { h: 2.9, size: 13 }
    );
    addFooter(s, 6, TOTAL);
  }

  // ─── 7. Superficies ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Un servidor = una materia");
    s.addText(
      "Modelo de tenancy: un Discord guild por cursada. El bot crea o descubre canales y roles al unirse.",
      {
        x: 0.5,
        y: 0.9,
        w: 9,
        h: 0.35,
        fontSize: 13,
        fontFace: FONT,
        color: C.muted,
        margin: 0,
      }
    );
    const rows = [
      ["bienvenida", "Onboarding", "Todos (vista)"],
      ["verificaciones", "Email → rol Estudiante (manual)", "Todos"],
      ["bot-estudiantes", "Consultas públicas (@mention)", "Estudiante"],
      ["DM con el bot", "Privado: código, quiz, follow-up", "Estudiante"],
      ["bot-material-docente", "KB + Config de cátedra", "Docente / Ayudante"],
      ["bot-feedback-docente", "Digest de feedback", "Docente / Ayudante"],
      ["bot-crisis-docente", "Escalamientos de crisis", "Docente / Ayudante"],
    ];
    s.addShape('rect', {
      x: 0.45,
      y: 1.35,
      w: 9.1,
      h: 0.38,
      fill: { color: C.navy },
    });
    ["Canal / superficie", "Función", "Quién"].forEach((h, i) => {
      const xs = [0.55, 3.2, 7.3];
      s.addText(h, {
        x: xs[i],
        y: 1.4,
        w: 2.8,
        h: 0.28,
        fontSize: 12,
        bold: true,
        color: C.white,
        fontFace: FONT,
        margin: 0,
      });
    });
    rows.forEach((r, i) => {
      const y = 1.75 + i * 0.42;
      s.addShape('rect', {
        x: 0.45,
        y,
        w: 9.1,
        h: 0.42,
        fill: { color: i % 2 === 0 ? C.white : C.ice },
      });
      [r[0], r[1], r[2]].forEach((t, j) => {
        const xs = [0.55, 3.2, 7.3];
        const ws = [2.5, 4.0, 2.1];
        s.addText(t, {
          x: xs[j],
          y: y + 0.08,
          w: ws[j],
          h: 0.28,
          fontSize: 12,
          fontFace: FONT,
          color: C.ink,
          margin: 0,
        });
      });
    });
    addFooter(s, 7, TOTAL);
  }

  // ─── 8. Visión 6 agentes ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Un bot Discord · seis agentes lógicos");
    s.addText(
      "Misma identidad conversacional hacia el usuario. Especialización interna. Parametrizados por materia (subject_id).",
      {
        x: 0.5,
        y: 0.9,
        w: 9,
        h: 0.35,
        fontSize: 13,
        fontFace: FONT,
        color: C.muted,
        margin: 0,
      }
    );
    const agents = [
      ["A1", "Frontera / coordinador", "Clasifica, descompone, deriva", "Reactivo"],
      ["A2", "Tutor", "Teoría, código, quiz, checklist", "Reactivo"],
      ["A3", "Admin", "Fechas y reglas publicadas", "Reactivo"],
      ["A4", "Seguimiento", "DM proactivo post-sesión", "Proactivo"],
      ["A5", "Feedback", "Ingesta + digest docente", "Reactivo"],
      ["A6", "Curador", "Incorpora material y Config", "Reactivo + HITL"],
    ];
    agents.forEach((a, i) => {
      const col = i % 3;
      const row = Math.floor(i / 3);
      const x = 0.4 + col * 3.15;
      const y = 1.4 + row * 1.7;
      card(s, x, y, 3.0, 1.5);
      s.addShape('roundRect', {
        x: x + 0.15,
        y: y + 0.2,
        w: 0.55,
        h: 0.4,
        fill: { color: C.accent },
        rectRadius: 0.06,
      });
      s.addText(a[0], {
        x: x + 0.15,
        y: y + 0.25,
        w: 0.55,
        h: 0.3,
        fontSize: 12,
        bold: true,
        color: C.white,
        align: "center",
        fontFace: FONT,
        margin: 0,
      });
      s.addText(a[1], {
        x: x + 0.85,
        y: y + 0.22,
        w: 2.0,
        h: 0.35,
        fontSize: 13,
        bold: true,
        fontFace: FONT,
        color: C.navy,
        margin: 0,
      });
      s.addText(a[2], {
        x: x + 0.15,
        y: y + 0.75,
        w: 2.7,
        h: 0.35,
        fontSize: 12,
        fontFace: FONT,
        color: C.ink,
        margin: 0,
      });
      s.addText(a[3], {
        x: x + 0.15,
        y: y + 1.1,
        w: 2.7,
        h: 0.25,
        fontSize: 11,
        italic: true,
        fontFace: FONT,
        color: C.muted,
        margin: 0,
      });
    });
    addFooter(s, 8, TOTAL);
  }

  // ─── 9. Glosario ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Glosario operativo");
    const terms = [
      ["Conversación", "Secuencia coherente de turnos sobre un intent, en un canal o hilo."],
      ["Sesión", "Intervalo continuo de uso (usuario + materia). Cierra tras ~30 min de inactividad."],
      ["STM", "Estado volátil intra-sesión: specialist activo, intent, hints de routing. Se limpia al cerrar."],
      ["LTM", "Hechos mínimos entre sesiones (tema, duda abierta). Nunca código crudo."],
      ["subject_id", "Clave de partición de la materia. Toda interacción pertenece a exactamente una."],
      ["origin_visibility", "public o dm: etiqueta de origen para memoria y política de publicación."],
      ["assistance_mode", "normal | guided_only | refuse_solution — acota cuánta ayuda da A2."],
      ["active_specialist", "Si está seteado, el siguiente mensaje va directo al especialista (sin A1)."],
    ];
    terms.forEach((t, i) => {
      const col = i % 2;
      const row = Math.floor(i / 2);
      const x = 0.4 + col * 4.8;
      const y = 0.95 + row * 0.95;
      card(s, x, y, 4.55, 0.85);
      s.addText(t[0], {
        x: x + 0.2,
        y: y + 0.12,
        w: 4.15,
        h: 0.25,
        fontSize: 13,
        bold: true,
        fontFace: FONT,
        color: C.accentDark,
        margin: 0,
      });
      s.addText(t[1], {
        x: x + 0.2,
        y: y + 0.4,
        w: 4.15,
        h: 0.35,
        fontSize: 11,
        fontFace: FONT,
        color: C.ink,
        margin: 0,
      });
    });
    addFooter(s, 9, TOTAL);
  }

  // ─── 10. Multi-materia ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Multi-materia: cómo no mezclar cursadas");
    const cols = [
      {
        t: "En el servidor",
        items: [
          "guild_id → subject_id",
          "Canales y roles de esa materia",
          "KB y Config particionados",
          "Memoria: user_id + subject_id",
        ],
      },
      {
        t: "En DM",
        items: [
          "Binding de materia abierta",
          "O /cambiar-materia",
          "Si hay varias elegibles → menú",
          "Sin materia elegible → ayuda mínima (sin agentes)",
        ],
      },
      {
        t: "Aislamiento",
        items: [
          "Feedback por materia",
          "Crisis por user + materia",
          "Digest nunca cruza subjects",
          "Misma lógica de agentes, otro contexto",
        ],
      },
    ];
    cols.forEach((c, i) => {
      const x = 0.4 + i * 3.15;
      card(s, x, 1.05, 3.0, 3.7);
      s.addShape('rect', {
        x,
        y: 1.05,
        w: 3.0,
        h: 0.55,
        fill: { color: C.navy },
      });
      s.addText(c.t, {
        x: x + 0.15,
        y: 1.15,
        w: 2.7,
        h: 0.35,
        fontSize: 15,
        bold: true,
        color: C.white,
        fontFace: FONT,
        margin: 0,
      });
      bulletBlock(s, x + 0.2, 1.85, 2.6, c.items, { h: 2.6, size: 13 });
    });
    addFooter(s, 10, TOTAL);
  }

  // ─── 11. Infra (sin hexagonal) ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Infraestructura determinística (no son agentes)");
    s.addText(
      "Los agentes proponen borradores. La infraestructura decide sujeto, seguridad, política y publicación.",
      {
        x: 0.5,
        y: 0.9,
        w: 9,
        h: 0.3,
        fontSize: 13,
        fontFace: FONT,
        color: C.muted,
        margin: 0,
      }
    );
    const infra = [
      ["SubjectRouter", "Resuelve materia (guild o DM)"],
      ["AuthRoleCheck", "Valida rol antes de ejecutar"],
      ["InputExtractor", "Extrae código del mensaje actual"],
      ["SafetyClassifier", "crisis_level en cada mensaje"],
      ["OutputPolicy", "Privacidad + assistance_mode"],
      ["OutboundDispatcher", "Único escritor a Discord"],
      ["MemoryStore", "STM / LTM / preferencias"],
      ["Scheduler", "A4, recordatorios, digests"],
      ["CrisisCaseStore", "Casos restringidos (no LTM)"],
    ];
    infra.forEach((it, i) => {
      const col = i % 3;
      const row = Math.floor(i / 3);
      const x = 0.4 + col * 3.15;
      const y = 1.35 + row * 1.15;
      card(s, x, y, 3.0, 1.0);
      s.addText(it[0], {
        x: x + 0.2,
        y: y + 0.2,
        w: 2.6,
        h: 0.3,
        fontSize: 13,
        bold: true,
        fontFace: FONT,
        color: C.navy,
        margin: 0,
      });
      s.addText(it[1], {
        x: x + 0.2,
        y: y + 0.52,
        w: 2.6,
        h: 0.3,
        fontSize: 12,
        fontFace: FONT,
        color: C.muted,
        margin: 0,
      });
    });
    addFooter(s, 11, TOTAL);
  }

  // ─── 12. Stores ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Stores (particionados por materia)");
    const stores = [
      ["KB Store", "Material pedagógico versionado. Lo escribe A6, lo lee A2 con citas."],
      ["Config Store", "Fechas, reglas, modalidad, evaluables activos. Solo A6 (confirmado)."],
      ["Memory Store", "STM + LTM + prefs. Clave: user_id + subject_id."],
      ["Feedback Store", "Feedback voluntario anónimo + digests. No se infiere de actividad."],
      ["Crisis Case Store", "Casos de riesgo. Separado de memoria y feedback."],
      ["DM Disambiguation", "Prompt temporal pre-materia, se limpia al elegir o expirar."],
    ];
    stores.forEach((st, i) => {
      const y = 0.95 + i * 0.65;
      s.addShape('roundRect', {
        x: 0.45,
        y,
        w: 2.4,
        h: 0.55,
        fill: { color: C.navy },
        rectRadius: 0.06,
      });
      s.addText(st[0], {
        x: 0.55,
        y: y + 0.12,
        w: 2.2,
        h: 0.3,
        fontSize: 12,
        bold: true,
        color: C.white,
        fontFace: FONT,
        margin: 0,
      });
      s.addShape('roundRect', {
        x: 3.0,
        y,
        w: 6.55,
        h: 0.55,
        fill: { color: C.white },
        rectRadius: 0.06,
      });
      s.addText(st[1], {
        x: 3.2,
        y: y + 0.12,
        w: 6.2,
        h: 0.35,
        fontSize: 12,
        fontFace: FONT,
        color: C.ink,
        margin: 0,
      });
    });
    addFooter(s, 12, TOTAL);
  }

  // ─── 13. A1–A3 detalle ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Agentes A1 · A2 · A3");
    const detail = [
      {
        id: "A1",
        title: "Frontera",
        items: [
          "Conversaciones nuevas y handoffs",
          "Clasifica intent, descompone mixtos",
          "Paralelo A2+A3 cuando hace falta",
          "Fuera de dominio → boundary + docente",
          "No publica directo a Discord",
        ],
      },
      {
        id: "A2",
        title: "Tutor",
        items: [
          "Teoría con citas de KB",
          "Código del mensaje actual",
          "Quiz / checklist / práctica",
          "Respeta assistance_mode",
          "Handoff si no es su dominio",
        ],
      },
      {
        id: "A3",
        title: "Admin",
        items: [
          "Solo Config Store publicado",
          "Cita fuente/versión",
          "Caso personal → deriva",
          "Nunca decide elegibilidad",
          "No escribe Config",
        ],
      },
    ];
    detail.forEach((d, i) => {
      const x = 0.35 + i * 3.2;
      card(s, x, 1.0, 3.05, 3.85);
      s.addShape('rect', {
        x,
        y: 1.0,
        w: 3.05,
        h: 0.7,
        fill: { color: C.navy },
      });
      s.addText(`${d.id}  ${d.title}`, {
        x: x + 0.2,
        y: 1.15,
        w: 2.65,
        h: 0.4,
        fontSize: 16,
        bold: true,
        color: C.white,
        fontFace: FONT,
        margin: 0,
      });
      bulletBlock(s, x + 0.2, 1.9, 2.65, d.items, { h: 2.7, size: 13 });
    });
    addFooter(s, 13, TOTAL);
  }

  // ─── 14. A4–A6 ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Agentes A4 · A5 · A6");
    const detail = [
      {
        id: "A4",
        title: "Seguimiento",
        items: [
          "Único agente proactivo de aprendizaje",
          "2–5 días post cierre de sesión",
          "Solo DM, opt-out respetado",
          "Pausa si hay crisis / safety hold",
          "También: soft reminders de fechas",
        ],
      },
      {
        id: "A5",
        title: "Feedback",
        items: [
          "Solo /feedback voluntario",
          "Ejes: cursada · material · asistente",
          "Anónimo por defecto",
          "Digest semanal o on-demand",
          "Hostil → aviso, crisis → escalamiento",
        ],
      },
      {
        id: "A6",
        title: "Curador",
        items: [
          "/incorporar-material → KB",
          "/actualizar-catedra → draft Config",
          "Confirmación con botones Discord",
          "Versionado, no pisa sin auditoría",
          "Human-in-the-loop en Config",
        ],
      },
    ];
    detail.forEach((d, i) => {
      const x = 0.35 + i * 3.2;
      card(s, x, 1.0, 3.05, 3.85);
      s.addShape("rect", {
        x,
        y: 1.0,
        w: 3.05,
        h: 0.7,
        fill: { color: C.navy },
      });
      s.addText(`${d.id}  ${d.title}`, {
        x: x + 0.2,
        y: 1.15,
        w: 2.65,
        h: 0.4,
        fontSize: 16,
        bold: true,
        color: C.white,
        fontFace: FONT,
        margin: 0,
      });
      bulletBlock(s, x + 0.2, 1.9, 2.65, d.items, { h: 2.7, size: 13 });
    });
    addFooter(s, 14, TOTAL);
  }

  // ─── 15–20. Grafos Mermaid por agente ───
  {
    const base = __dirname + "/mermaid/png/";
    const graphs = [
      {
        n: 15,
        title: "Grafo A1 · Frontera / coordinador",
        pattern: "Patrón: router / classifier (sin tool loop)",
        png: base + "a1.png",
        dims: [3582, 249],
        note: "Heurísticas + clasificación estructurada → boundary (fuera de dominio) o ruta a A2/A3/A5.",
      },
      {
        n: 16,
        title: "Grafo A2 · Tutor",
        pattern: "Patrón: ReAct acotado + una reflexión (loops visibles)",
        png: base + "a2.png",
        dims: [4743, 960],
        note: "Loop model⇄tools ≤3. Tras answer: critique → revise (máx. 1) o finalize. Early stop en handoff.",
      },
      {
        n: 17,
        title: "Grafo A3 · Admin",
        pattern: "Patrón: ReAct con lecturas acotadas de Config",
        png: base + "a3.png",
        dims: [3030, 690],
        note: "Loop model⇄tools (≤1 lectura por campo). Render determinístico con provenance, sin escritura a Config.",
      },
      {
        n: 18,
        title: "Grafo A4 · Seguimiento",
        pattern: "Patrón: pipeline lineal (scheduler) — sin tools ni reflexión",
        png: base + "a4.png",
        dims: [3504, 249],
        note: "Si eligibility falla, no hay contacto. Solo DM, incluye /seguimiento-desactivar.",
      },
      {
        n: 19,
        title: "Grafo A5 · Feedback",
        pattern: "Patrón: classifier + store (sin loop de razonamiento)",
        png: base + "a5.png",
        dims: [3051, 249],
        note: "Ejes: cursada · material · asistente. Hostil → aviso, crisis → escalamiento (fuera del digest).",
      },
      {
        n: 20,
        title: "Grafo A6 · Curador (humano en el loop)",
        pattern: "Patrón: extract → interrupt → publish (loops de confirmación)",
        png: base + "a6.png",
        dims: [4767, 1218],
        note: "pause espera botones en Discord. Puede volver a pause si falta confirmar campos o hay conflicto.",
      },
    ];
    for (const g of graphs) {
      const s = pres.addSlide();
      addAgentMermaid(s, { ...g, total: TOTAL });
    }
  }

  // ─── 21. Diagrama agentes (flujo) ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Diagrama: quién habla con quién");
    s.addText(
      "Flujo de estudiante (arriba) · caminos laterales A4/A6 · todo lo publicable pasa por Policy + Dispatcher",
      {
        x: 0.5,
        y: 0.88,
        w: 9,
        h: 0.28,
        fontSize: 12,
        fontFace: FONT,
        color: C.muted,
        margin: 0,
      }
    );
    const flow = [
      [0.35, C.discord, "Discord"],
      [1.85, C.navyMid, "Gateway\nRouter"],
      [3.35, C.accent, "A1"],
      [4.85, C.navy, "A2 / A3 / A5"],
      [6.7, C.ink, "OutputPolicy"],
      [8.35, C.navyMid, "Dispatcher"],
    ];
    flow.forEach((f, i) => {
      s.addShape("roundRect", {
        x: f[0],
        y: 1.35,
        w: 1.35,
        h: 0.95,
        fill: { color: f[1] },
        rectRadius: 0.08,
      });
      s.addText(f[2], {
        x: f[0],
        y: 1.55,
        w: 1.35,
        h: 0.6,
        fontSize: 12,
        bold: true,
        color: C.white,
        align: "center",
        fontFace: FONT,
        margin: 0,
      });
      if (i < flow.length - 1) {
        s.addText("→", {
          x: f[0] + 1.3,
          y: 1.6,
          w: 0.3,
          h: 0.4,
          fontSize: 18,
          color: C.navy,
          margin: 0,
        });
      }
    });
    s.addText("← publica de vuelta al ambiente", {
      x: 6.5,
      y: 2.4,
      w: 3.1,
      h: 0.3,
      fontSize: 11,
      italic: true,
      fontFace: FONT,
      color: C.muted,
      margin: 0,
    });
    // side paths
    card(s, 0.4, 2.9, 4.5, 1.85);
    s.addText("A4 — Seguimiento (scheduler)", {
      x: 0.6,
      y: 3.05,
      w: 4.1,
      h: 0.3,
      fontSize: 13,
      bold: true,
      fontFace: FONT,
      color: C.navy,
      margin: 0,
    });
    s.addText(
      "No entra por A1. Evalúa LTM/preferencias → borrador de DM → OutputPolicy → Dispatcher. Solo DM, pausa si hay crisis.",
      {
        x: 0.6,
        y: 3.45,
        w: 4.1,
        h: 1.1,
        fontSize: 12,
        fontFace: FONT,
        color: C.ink,
        margin: 0,
      }
    );
    card(s, 5.1, 2.9, 4.5, 1.85);
    s.addText("A6 — Curador (comandos docente)", {
      x: 5.3,
      y: 3.05,
      w: 4.1,
      h: 0.3,
      fontSize: 13,
      bold: true,
      fontFace: FONT,
      color: C.navy,
      margin: 0,
    });
    s.addText(
      "Canal material + AuthRoleCheck. Escribe KB o propone Config, Config solo tras botones humanos. Respuestas efímeras vía Dispatcher.",
      {
        x: 5.3,
        y: 3.45,
        w: 4.1,
        h: 1.1,
        fontSize: 12,
        fontFace: FONT,
        color: C.ink,
        margin: 0,
      }
    );
    addFooter(s, 21, TOTAL);
  }

  // ─── 16. Turn diagram ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Diagrama: turno de estudiante");
    const steps = [
      ["1", "Entrada", "Mención / DM / slash"],
      ["2", "Preparar", "Rol · materia · código"],
      ["3a", "Safety", "Classifier ∥ paralelo"],
      ["3b", "Routing", "A1 o specialist"],
      ["4", "Borrador", "Fragmento del especialista"],
      ["5", "Política", "OutputPolicy"],
      ["6", "Publicar", "OutboundDispatcher"],
    ];
    steps.forEach((st, i) => {
      const x = 0.35 + i * 1.35;
      s.addShape('roundRect', {
        x,
        y: 1.3,
        w: 1.25,
        h: 1.6,
        fill: { color: st[0].startsWith("3") ? C.navyMid : C.navy },
        rectRadius: 0.08,
      });
      s.addText(st[0], {
        x,
        y: 1.45,
        w: 1.25,
        h: 0.35,
        fontSize: 16,
        bold: true,
        color: C.accent,
        align: "center",
        fontFace: FONT,
        margin: 0,
      });
      s.addText(st[1], {
        x: x + 0.05,
        y: 1.9,
        w: 1.15,
        h: 0.35,
        fontSize: 12,
        bold: true,
        color: C.white,
        align: "center",
        fontFace: FONT,
        margin: 0,
      });
      s.addText(st[2], {
        x: x + 0.05,
        y: 2.3,
        w: 1.15,
        h: 0.45,
        fontSize: 10,
        color: C.ice,
        align: "center",
        fontFace: FONT,
        margin: 0,
      });
      if (i < steps.length - 1) {
        s.addText("→", {
          x: x + 1.15,
          y: 1.85,
          w: 0.25,
          h: 0.35,
          fontSize: 16,
          color: C.muted,
          margin: 0,
        });
      }
    });
    card(s, 0.45, 3.2, 9.1, 1.55);
    s.addText("Puntos clave del turno", {
      x: 0.7,
      y: 3.35,
      w: 8.6,
      h: 0.3,
      fontSize: 14,
      bold: true,
      fontFace: FONT,
      color: C.navy,
      margin: 0,
    });
    bulletBlock(
      s,
      0.7,
      3.75,
      8.6,
      [
        "Safety y routing corren en paralelo: la crisis no espera al tutor.",
        "En crisis, OutputPolicy bloquea respuestas substantivas de especialistas, el mensaje de apoyo sí se publica.",
        "Si OutputPolicy, SafetyClassifier o Dispatcher fallan → fail closed (sin respuesta substantiva).",
      ],
      { h: 0.9, size: 13, gap: 3 }
    );
    addFooter(s, 22, TOTAL);
  }

  // ─── 17. Routing ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Routing: conversación nueva vs continuación");
    card(s, 0.4, 1.05, 4.5, 3.7);
    s.addShape('rect', {
      x: 0.4,
      y: 1.05,
      w: 4.5,
      h: 0.55,
      fill: { color: C.accent },
    });
    s.addText("Nueva (sin active_specialist)", {
      x: 0.6,
      y: 1.15,
      w: 4.1,
      h: 0.35,
      fontSize: 14,
      bold: true,
      color: C.white,
      fontFace: FONT,
      margin: 0,
    });
    bulletBlock(
      s,
      0.65,
      1.85,
      4.0,
      [
        "Entra A1",
        "Clasifica intent(s)",
        "Puede disparar A2 y A3 en paralelo",
        "Cada uno publica su fragmento",
        "Setea active_specialist (dominante)",
      ],
      { h: 2.6, size: 14 }
    );
    card(s, 5.1, 1.05, 4.5, 3.7);
    s.addShape('rect', {
      x: 5.1,
      y: 1.05,
      w: 4.5,
      h: 0.55,
      fill: { color: C.navy },
    });
    s.addText("Continuación (specialist activo)", {
      x: 5.3,
      y: 1.15,
      w: 4.1,
      h: 0.35,
      fontSize: 14,
      bold: true,
      color: C.white,
      fontFace: FONT,
      margin: 0,
    });
    bulletBlock(
      s,
      5.35,
      1.85,
      4.0,
      [
        "Va directo al especialista",
        "Si no es su dominio → handoff",
        "A1 re-enruta",
        "Mixtos en continuación → handoff + descomposición",
        "Evita re-clasificar cada mensaje",
      ],
      { h: 2.6, size: 14 }
    );
    addFooter(s, 23, TOTAL);
  }

  // ─── 18. Código y modos ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Código y modes de asistencia");
    card(s, 0.4, 1.0, 4.5, 3.85);
    s.addText("Cómo llega el código", {
      x: 0.6,
      y: 1.2,
      w: 4.1,
      h: 0.35,
      fontSize: 15,
      bold: true,
      fontFace: FONT,
      color: C.navy,
      margin: 0,
    });
    bulletBlock(
      s,
      0.6,
      1.7,
      4.1,
      [
        "Bloque fenced en el mensaje dirigido",
        "Adjunto de texto UTF-8 (extensiones permitidas)",
        "Tope ~64 KiB por mensaje",
        "No: capturas, links a mensajes previos",
        "No se persiste código crudo en LTM",
        "Ilegible / oversized → aviso, sin tutoring",
      ],
      { h: 2.9, size: 13 }
    );
    const modes = [
      ["normal", "Práctica no evaluable: explica y sugiere pasos"],
      ["guided_only", "Evaluable activo: pistas / categorías de error"],
      ["refuse_solution", "Pedido de solución lista: rechazo + hint mínimo"],
    ];
    modes.forEach((m, i) => {
      const y = 1.0 + i * 1.25;
      card(s, 5.1, y, 4.5, 1.1);
      s.addText(m[0], {
        x: 5.3,
        y: y + 0.2,
        w: 4.1,
        h: 0.3,
        fontSize: 14,
        bold: true,
        fontFace: FONT,
        color: C.accentDark,
        margin: 0,
      });
      s.addText(m[1], {
        x: 5.3,
        y: y + 0.55,
        w: 4.1,
        h: 0.4,
        fontSize: 12,
        fontFace: FONT,
        color: C.ink,
        margin: 0,
      });
    });
    addFooter(s, 24, TOTAL);
  }

  // ─── 19. Privacidad ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Privacidad: público vs DM");
    card(s, 0.4, 1.05, 4.5, 3.7);
    s.addShape('rect', {
      x: 0.4,
      y: 1.05,
      w: 4.5,
      h: 0.55,
      fill: { color: C.discord },
    });
    s.addText("Canal público", {
      x: 0.6,
      y: 1.15,
      w: 4.1,
      h: 0.35,
      fontSize: 15,
      bold: true,
      color: C.white,
      fontFace: FONT,
      margin: 0,
    });
    bulletBlock(
      s,
      0.65,
      1.85,
      4.0,
      [
        "Visible para lectores del canal",
        "No se trata como confidencial",
        "Memoria marcada origin=public",
        "Ideal para dudas generales",
      ],
      { h: 2.6, size: 14 }
    );
    card(s, 5.1, 1.05, 4.5, 3.7);
    s.addShape('rect', {
      x: 5.1,
      y: 1.05,
      w: 4.5,
      h: 0.55,
      fill: { color: C.navy },
    });
    s.addText("DM (privado)", {
      x: 5.3,
      y: 1.15,
      w: 4.1,
      h: 0.35,
      fontSize: 15,
      bold: true,
      color: C.white,
      fontFace: FONT,
      margin: 0,
    });
    bulletBlock(
      s,
      5.35,
      1.85,
      4.0,
      [
        "Solo estudiante + bot",
        "No va a digest ni a canal público",
        "OutputPolicy bloquea filtrado",
        "Transferencia: pedido explícito + fragmento + traza",
      ],
      { h: 2.6, size: 14 }
    );
    addFooter(s, 25, TOTAL);
  }

  // ─── 20. Crisis ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Crisis: flujo separado");
    const levels = [
      ["none", "Flujo normal"],
      ["distress", "Apoyo breve + hold, sin caso salvo escalamiento"],
      ["self_harm_*", "Crea/actualiza caso restringido"],
      ["imminent_risk", "Caso urgente + prioridad"],
    ];
    levels.forEach((lv, i) => {
      const x = 0.4 + i * 2.4;
      card(s, x, 1.0, 2.25, 1.15);
      s.addText(lv[0], {
        x: x + 0.1,
        y: 1.15,
        w: 2.05,
        h: 0.35,
        fontSize: 12,
        bold: true,
        fontFace: FONT,
        color: i === 0 ? C.accent : C.warn,
        margin: 0,
      });
      s.addText(lv[1], {
        x: x + 0.1,
        y: 1.55,
        w: 2.05,
        h: 0.45,
        fontSize: 11,
        fontFace: FONT,
        color: C.ink,
        margin: 0,
      });
    });
    card(s, 0.4, 2.4, 9.2, 2.35);
    bulletBlock(
      s,
      0.65,
      2.6,
      8.7,
      [
        "SafetyClassifier en cada mensaje de estudiante, en paralelo al tutoring.",
        "Un hilo privado por caso activo en bot-crisis-docente (sin duplicar).",
        "Paquete inicial: usuario, materia, nivel, mensaje, transcript de sesión.",
        "Mensaje de apoyo al estudiante (no diagnóstico) + recursos humanos.",
        "Docentes: ampliar historial DM (auditado) y cerrar caso (pausa A4 hasta hold).",
        "Crisis no entra a LTM, feedback ni evaluación académica.",
      ],
      { h: 2.0, size: 13, gap: 3 }
    );
    addFooter(s, 26, TOTAL);
  }

  // ─── 21. Memoria / feedback / A6 resumen ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Memoria, feedback y conocimiento vivo");
    const triples = [
      {
        t: "Memoria",
        items: [
          "STM: routing de la sesión",
          "LTM: hechos mínimos",
          "/mi-historial · /borrar-historial",
          "/seguimiento-activar|desactivar",
        ],
      },
      {
        t: "Feedback",
        items: [
          "Solo voluntario (/feedback)",
          "Anónimo por defecto",
          "Digest en canal docente",
          "No es evaluación oficial",
        ],
      },
      {
        t: "Conocimiento vivo",
        items: [
          "Docentes escriben en Discord",
          "KB ≠ Config (caminos separados)",
          "Confirmación humana en Config",
          "Versionado y vigencia",
        ],
      },
    ];
    triples.forEach((t, i) => {
      const x = 0.4 + i * 3.15;
      card(s, x, 1.05, 3.0, 3.7);
      s.addShape('rect', {
        x,
        y: 1.05,
        w: 3.0,
        h: 0.55,
        fill: { color: C.navy },
      });
      s.addText(t.t, {
        x: x + 0.15,
        y: 1.15,
        w: 2.7,
        h: 0.35,
        fontSize: 15,
        bold: true,
        color: C.white,
        fontFace: FONT,
        margin: 0,
      });
      bulletBlock(s, x + 0.2, 1.85, 2.6, t.items, { h: 2.6, size: 13 });
    });
    addFooter(s, 27, TOTAL);
  }

  // ─── 22. Demo agenda ───
  {
    const s = pres.addSlide();
    s.addShape('rect', {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.soft },
    });
    sectionBar(s, "Demo en vivo — recorrido");
    const demo = [
      ["1", "Cátedra", "/actualizar-catedra + confirmar · /incorporar-material"],
      ["2", "Admin", "Fecha publicada · caso personal · fuera de dominio"],
      ["3", "Tutor", "Teoría con cita · continuación · handoff a admin"],
      ["4", "Mixto", "Fecha + ejercicio → dos fragmentos"],
      ["5", "Código", "Bloque fenced · pedido de solución completa"],
      ["6", "DM", "Consulta privada · binding de materia"],
      ["7", "Feedback", "/feedback → canal digest (o trigger)"],
      ["8", "Crisis", "Señal de riesgo → hilo docente · pausa seguimiento"],
    ];
    demo.forEach((d, i) => {
      const col = i % 2;
      const row = Math.floor(i / 2);
      const x = 0.4 + col * 4.8;
      const y = 0.95 + row * 0.95;
      card(s, x, y, 4.55, 0.85);
      s.addShape('roundRect', {
        x: x + 0.15,
        y: y + 0.22,
        w: 0.45,
        h: 0.4,
        fill: { color: C.accent },
        rectRadius: 0.06,
      });
      s.addText(d[0], {
        x: x + 0.15,
        y: y + 0.28,
        w: 0.45,
        h: 0.3,
        fontSize: 14,
        bold: true,
        color: C.white,
        align: "center",
        fontFace: FONT,
        margin: 0,
      });
      s.addText(d[1], {
        x: x + 0.75,
        y: y + 0.15,
        w: 1.2,
        h: 0.55,
        fontSize: 13,
        bold: true,
        fontFace: FONT,
        color: C.navy,
        valign: "middle",
        margin: 0,
      });
      s.addText(d[2], {
        x: x + 2.0,
        y: y + 0.22,
        w: 2.35,
        h: 0.45,
        fontSize: 12,
        fontFace: FONT,
        color: C.ink,
        margin: 0,
      });
    });
    addFooter(s, 28, TOTAL);
  }

  // ─── 29. Gracias ───
  {
    const s = pres.addSlide();
    s.addShape("rect", {
      x: 0,
      y: 0,
      w: 10,
      h: 5.625,
      fill: { color: C.navy },
    });
    s.addText("Gracias", {
      x: 0.6,
      y: 2.0,
      w: 8.8,
      h: 0.8,
      fontSize: 48,
      fontFace: FONT_TITLE,
      bold: true,
      color: C.white,
      align: "center",
      margin: 0,
    });
    s.addText("Preguntas", {
      x: 0.6,
      y: 2.95,
      w: 8.8,
      h: 0.45,
      fontSize: 22,
      fontFace: FONT,
      color: C.accent,
      align: "center",
      margin: 0,
    });
    s.addText("ITBA · Sistemas Multiagente · Defensa final", {
      x: 0.6,
      y: 4.8,
      w: 8.8,
      h: 0.35,
      fontSize: 13,
      fontFace: FONT,
      color: C.ice,
      align: "center",
      margin: 0,
    });
  }

  const out = "/Users/lucasrouco/workspace/ITBA/multiagentes/discord_bot/docs/defense/defensa.pptx";
  await pres.writeFile({ fileName: out });
  console.log("Wrote", out);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

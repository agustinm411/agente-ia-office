// Pruebas de las acciones del complemento de Office con dobles simples de Office.js.
// Ejecutar: node --test server/tests/office/
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const path = require("path");

const A = require(path.join(__dirname, "../../app/static/office/acciones.js"));
const T = A._test;

// ------------------------------------------------------------------ Excel falso
function colName(i) { let s = ""; i++; while (i > 0) { const m = (i - 1) % 26; s = String.fromCharCode(65 + m) + s; i = Math.floor((i - 1) / 26); } return s; }

class FakeSheet {
  constructor(name) { this.name = name; this.cells = {}; this.charts = new FakeCharts(this); }
  key(r, c) { return r + "," + c; }
  get(r, c) { return this.cells[this.key(r, c)] || { v: "", f: "" }; }
  set(r, c, x) {
    if (x === null) return;
    if (typeof x === "string" && x.startsWith("=")) this.cells[this.key(r, c)] = { v: 0, f: x };
    else this.cells[this.key(r, c)] = { v: x, f: x };
  }
  getRange(ref) {
    const [a, b] = ref.split(":"), p = T.parseCell(a), q = b ? T.parseCell(b) : p;
    return new FakeRange(this, p.row, p.col, q.row - p.row + 1, q.col - p.col + 1);
  }
  getUsedRange() {
    let mr = -1, mc = -1;
    Object.keys(this.cells).forEach((k) => { const [r, c] = k.split(",").map(Number); if (this.cells[k].v !== "") { mr = Math.max(mr, r); mc = Math.max(mc, c); } });
    return new FakeRange(this, 0, 0, mr + 1, mc + 1);
  }
  getUsedRangeOrNullObject() { const u = this.getUsedRange(); if (!u.rowCount) u.isNullObject = true; return u; }
  load() {}
}

class FakeRange {
  constructor(sheet, r, c, rows, cols) {
    Object.assign(this, { worksheet: sheet, r, c, rowCount: rows, columnCount: cols, columnIndex: c, isNullObject: false });
    this.format = { font: {}, fill: {}, autofitColumns: () => { this.autofit = true; } };
    this.sort = { apply: (fields, mc, hasHeaders) => this._sort(fields[0], hasHeaders) };
  }
  get address() { return this.worksheet.name + "!" + colName(this.c) + (this.r + 1) + ":" + colName(this.c + this.columnCount - 1) + (this.r + this.rowCount); }
  grid(field) { const out = []; for (let i = 0; i < this.rowCount; i++) { const row = []; for (let j = 0; j < this.columnCount; j++) row.push(this.worksheet.get(this.r + i, this.c + j)[field]); out.push(row); } return out; }
  get values() { return this.grid("v"); }
  get formulas() { return this.grid("f"); }
  set formulas(rows) {
    assert.strictEqual(rows.length, this.rowCount, "filas del arreglo");
    rows.forEach((row, i) => { assert.strictEqual(row.length, this.columnCount, "columnas del arreglo"); row.forEach((x, j) => this.worksheet.set(this.r + i, this.c + j, x)); });
  }
  set numberFormat(rows) { assert.strictEqual(rows.length, this.rowCount); this._nf = rows; }
  getCell(i, j) { return new FakeRange(this.worksheet, this.r + i, this.c + j, 1, 1); }
  getResizedRange(dr, dc) { return new FakeRange(this.worksheet, this.r, this.c, this.rowCount + dr, this.columnCount + dc); }
  clear() { for (let i = 0; i < this.rowCount; i++) for (let j = 0; j < this.columnCount; j++) delete this.worksheet.cells[this.worksheet.key(this.r + i, this.c + j)]; }
  _sort(field, hasHeaders) {
    const rows = this.grid("v"), head = hasHeaders ? rows.shift() : null;
    rows.sort((x, y) => (x[field.key] > y[field.key] ? 1 : -1) * (field.ascending ? 1 : -1));
    if (head) rows.unshift(head);
    rows.forEach((row, i) => row.forEach((v, j) => this.worksheet.set(this.r + i, this.c + j, v)));
  }
  load() {}
}

class FakeCharts { constructor(s) { this.s = s; this.items = []; } add(type, range) { const ch = { type, range, title: {}, name: "Gráfico 1", setPosition: (c) => { ch.at = c; }, load() {} }; this.items.push(ch); return ch; } }

function fakeExcel() {
  const sheets = [new FakeSheet("Hoja1")];
  const ctx = {
    workbook: {
      worksheets: {
        items: sheets, load() {},
        getItem: (n) => sheets.find((s) => s.name === n),
        getActiveWorksheet: () => sheets[0],
        add: (n) => { const s = new FakeSheet(n); sheets.push(s); return s; }
      },
      getSelectedRange: () => sheets[0].getRange("A1")
    },
    sync: () => Promise.resolve()
  };
  global.Excel = { run: (fn) => fn(ctx) };
  return { ctx, sheets };
}

// ------------------------------------------------------------------- Word falso
function fakeWord(texts) {
  const paras = texts.map((t) => ({ text: t, style: "Normal", tableNestingLevel: 0, font: {},
    insertText(x, loc) { if (loc === "Replace") this.text = x; } }));
  const body = {
    paragraphs: { items: paras, load() {} },
    insertParagraph(t, loc) { const p = { text: t, style: "Normal", font: {}, tableNestingLevel: 0 }; if (loc === "Start") paras.unshift(p); else paras.push(p); return p; },
    search(q) { const items = []; paras.forEach((p) => { let i = p.text.indexOf(q); while (i >= 0) { items.push({ insertText: (x) => { p.text = p.text.replace(q, x); } }); i = p.text.indexOf(q, i + q.length); } }); return { items, load() {} }; },
    insertTable(rows, cols, loc, values) { const t = { rows, cols, values, insertParagraph: (c) => ({ text: c, font: {} }) }; body.tables.push(t); return t; },
    tables: []
  };
  const ctx = { document: { body, getSelection: () => ({ text: "seleccionado", font: {}, load() {}, paragraphs: { items: [paras[0]], load() {}, getLast: () => paras[0] } }) }, sync: () => Promise.resolve() };
  global.Word = { run: (fn) => fn(ctx), BuiltInStyleName: { Normal: "Normal", Heading1: "Heading1", Title: "Title", Caption: "Caption" } };
  return { ctx, paras, body };
}

// -------------------------------------------------------------- PowerPoint falso
function fakePpt() {
  let nextId = 1;
  const pendingDeletes = [];
  function shape(name, text) { return { id: String(nextId++), name, type: "Placeholder", textFrame: { textRange: { text, load() {} } } }; }
  function slide(shapes) {
    const s = { shapes: { items: shapes, load() {}, getItem: (id) => shapes.find((x) => x.id === id), addTextBox: (t) => { const x = shape("TextBox", t); shapes.push(x); return x; } }, delete() { pendingDeletes.push(s); } };
    return s;
  }
  const layouts = { items: [{ name: "Title Slide", id: "L0" }, { name: "Title and Content", id: "L1" }], load() {} };
  const slides = {
    items: [slide([shape("Title 1", "Inicio"), shape("Subtitle 2", "Sub")])], load() {},
    add(opts) { slides.items.push(slide([shape("Title 1", ""), shape(opts.layoutId === "L1" ? "Content Placeholder 2" : "Subtitle 2", "")])); }
  };
  // Como en Office.js, los borrados se aplican al sincronizar.
  const sync = () => { pendingDeletes.splice(0).forEach((s) => slides.items.splice(slides.items.indexOf(s), 1)); return Promise.resolve(); };
  const ctx = { presentation: { slides, slideMasters: { items: [{ id: "M0", layouts }], load() {} } }, sync };
  global.PowerPoint = { run: (fn) => fn(ctx) };
  return { ctx, slides };
}

// ------------------------------------------------------------------- pruebas
test("utilidades", () => {
  assert.strictEqual(T.colToIndex("A"), 0);
  assert.strictEqual(T.colToIndex("AA"), 26);
  assert.deepStrictEqual(T.parseCell("$C$10"), { col: 2, row: 9 });
  assert.throws(() => T.parseCell("10C"));
  assert.strictEqual(T.stripSheet("Hoja1!A1:B2"), "A1:B2");
  assert.strictEqual(T.builtInStyle("Heading 1", { Heading1: "H1" }), "H1");
  assert.strictEqual(T.builtInStyle("Text Body", { Normal: "N" }), "N");
  assert.strictEqual(T.builtInStyle("Mi estilo", { Normal: "N" }), null);
  const r = T.cleanRows([["Nombre"], ["  ana  "], [""], ["ana"]], [["Nombre"], ["  ana  "], [""], ["ana"]], { remove_duplicates: true });
  assert.deepStrictEqual(r.rows, [["Nombre"], ["ana"]]);
  assert.deepStrictEqual(r.summary, { rows_before: 3, rows_after: 1, removed_empty: 1, removed_duplicates: 1 });
});

test("la acción debe coincidir con la aplicación abierta", async () => {
  fakeExcel();
  const r = await A.ejecutar("Excel", "writer_read", {});
  assert.strictEqual(r.ok, false);
  assert.match(r.error, /es para Word/);
  const r2 = await A.ejecutar("Excel", "document_open", {});
  assert.strictEqual(r2.ok, false);
});

test("Excel: escribir, leer, ordenar, limpiar, formato y gráfico", async () => {
  const { sheets } = fakeExcel();
  let r = await A.ejecutar("Excel", "calc_write_range", { start_cell: "A1", values: [["Nombre", "Edad"], ["Luis", 40], ["Ana", 30], ["Total", "=SUM(B2:B3)"]] });
  assert.ok(r.ok, r.error);
  assert.strictEqual(r.output.range, "A1:B4");
  r = await A.ejecutar("Excel", "calc_read_range", { range: "A1:B4" });
  assert.deepStrictEqual(r.output.values[3][1], { f: "=SUM(B2:B3)", v: 0 });
  r = await A.ejecutar("Excel", "calc_read_range", { range: "A1:B4", max_cells: 4 });
  assert.strictEqual(r.output.values.length, 2);
  assert.ok(r.output.note);
  r = await A.ejecutar("Excel", "calc_sort", { range: "A1:B3", column: "B", has_header: true });
  assert.ok(r.ok, r.error);
  assert.strictEqual(sheets[0].get(1, 0).v, "Ana");
  r = await A.ejecutar("Excel", "calc_format_range", { range: "A1:B4", number_format: "0.00", bold: true, background: "#FFFF00", autofit: true });
  assert.ok(r.ok, r.error);
  r = await A.ejecutar("Excel", "calc_info", {});
  assert.strictEqual(r.output.sheets[0].used_range, "A1:B4");
  r = await A.ejecutar("Excel", "calc_create_chart", { data_range: "A1:B3", chart_type: "pie", title: "Edades", anchor_cell: "D2" });
  assert.ok(r.ok, r.error);
  assert.strictEqual(sheets[0].charts.items[0].type, "Pie");
  r = await A.ejecutar("Excel", "calc_add_sheet", { name: "Resumen" });
  assert.strictEqual(sheets.length, 2);
  sheets[0].set(5, 0, "  x  "); sheets[0].set(7, 0, "x");
  r = await A.ejecutar("Excel", "calc_clean_range", { range: "A5:A8", has_header: false, remove_duplicates: true });
  assert.ok(r.ok, r.error);
  assert.deepStrictEqual(r.output, { rows_before: 4, rows_after: 1, removed_empty: 2, removed_duplicates: 1 });
  assert.strictEqual(sheets[0].get(4, 0).v, "x");
});

test("Word: leer, insertar, reemplazar, estilos, formato y tabla", async () => {
  const { paras, body } = fakeWord(["Hola mundo", "Segundo párrafo"]);
  let r = await A.ejecutar("Word", "writer_read", {});
  assert.strictEqual(r.output.total_paragraphs, 2);
  r = await A.ejecutar("Word", "writer_read", { scope: "selection" });
  assert.strictEqual(r.output.selection, "seleccionado");
  r = await A.ejecutar("Word", "writer_insert_text", { text: "Título\nCuerpo", position: "end", paragraph_style: "Heading 1" });
  assert.ok(r.ok, r.error);
  assert.strictEqual(paras[2].styleBuiltIn, "Heading1");
  r = await A.ejecutar("Word", "writer_insert_text", { text: "Primero", position: "start" });
  assert.strictEqual(paras[0].text, "Primero");
  r = await A.ejecutar("Word", "writer_replace_paragraphs", { changes: [{ index: 1, text: "Hola Chile" }] });
  assert.strictEqual(paras[1].text, "Hola Chile");
  r = await A.ejecutar("Word", "writer_find_replace", { search: "Chile", replace: "mundo" });
  assert.strictEqual(r.output.replacements, 1);
  r = await A.ejecutar("Word", "writer_find_replace", { search: "m(u)ndo", replace: "M$1NDO", regex: true });
  assert.strictEqual(paras[1].text, "Hola MuNDO");
  r = await A.ejecutar("Word", "writer_apply_style", { style: "Mi estilo", indexes: [0] });
  assert.strictEqual(paras[0].style, "Mi estilo");
  r = await A.ejecutar("Word", "writer_format_text", { indexes: [0, 1], bold: true, underline: true, color: "#FF0000" });
  assert.strictEqual(paras[1].font.underline, "Single");
  r = await A.ejecutar("Word", "writer_insert_table", { rows: [["A", "B"], [1]], caption: "Tabla 1" });
  assert.ok(r.ok, r.error);
  assert.deepStrictEqual(body.tables[0].values, [["A", "B"], ["1", ""]]);
  r = await A.ejecutar("Word", "writer_list_styles", {});
  assert.ok(r.output.styles.length > 0);
});

test("PowerPoint: leer, agregar, cambiar y borrar diapositivas", async () => {
  const { slides } = fakePpt();
  let r = await A.ejecutar("PowerPoint", "impress_read", {});
  assert.deepStrictEqual(r.output.slides[0], { index: 0, title: "Inicio", texts: ["Sub"] });
  r = await A.ejecutar("PowerPoint", "impress_add_slides", { slides: [{ title: "Agenda", bullets: ["Uno", "Dos"], notes: "x" }] });
  assert.ok(r.ok, r.error);
  assert.deepStrictEqual(r.output.added_indexes, [1]);
  assert.match(r.output.note, /notas/);
  assert.strictEqual(slides.items[1].shapes.items[1].textFrame.textRange.text, "Uno\nDos");
  r = await A.ejecutar("PowerPoint", "impress_update_slide", { index: 1, title: "Temario" });
  assert.strictEqual(slides.items[1].shapes.items[0].textFrame.textRange.text, "Temario");
  r = await A.ejecutar("PowerPoint", "impress_update_slide", { index: 9, title: "x" });
  assert.strictEqual(r.ok, false);
  r = await A.ejecutar("PowerPoint", "impress_delete_slides", { indexes: [0] });
  assert.deepStrictEqual(r.output, { deleted: [0], total_slides: 1 });
});

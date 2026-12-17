/* OfiAgente: acciones permitidas ejecutadas con Office.js en Word, Excel y PowerPoint.
 * Solo se ejecutan las acciones de esta lista; nunca código recibido del servidor.
 * Los nombres coinciden con el catálogo del servidor (writer_* = Word, calc_* = Excel,
 * impress_* = PowerPoint). */
(function (root) {
  "use strict";

  // ------------------------------------------------------------ utilidades puras
  function colToIndex(letters) {
    var n = 0;
    letters = String(letters).toUpperCase();
    for (var i = 0; i < letters.length; i++) n = n * 26 + (letters.charCodeAt(i) - 64);
    return n - 1;
  }

  function parseCell(ref) {
    var m = /^\$?([A-Za-z]{1,3})\$?(\d+)$/.exec(String(ref).trim());
    if (!m) throw new Error("Celda no válida: " + ref);
    return { col: colToIndex(m[1]), row: parseInt(m[2], 10) - 1 };
  }

  function stripSheet(address) {
    var i = String(address).lastIndexOf("!");
    return i >= 0 ? address.slice(i + 1) : address;
  }

  function cellOut(value, formula) {
    if (typeof formula === "string" && formula.charAt(0) === "=") return { f: formula, v: value };
    return value;
  }

  // Misma lógica que calc_clean_range en LibreOffice.
  function cleanRows(values, formulas, opts) {
    var trim = opts.trim !== false, hasHeader = opts.has_header !== false;
    var rows = values.map(function (row, r) {
      return row.map(function (v, c) {
        var f = formulas[r][c];
        if (typeof f === "string" && f.charAt(0) === "=") return f;
        if (typeof v === "string" && trim) return v.split(/\s+/).filter(Boolean).join(" ");
        return v;
      });
    });
    var header = [];
    if (hasHeader && rows.length) { header = [rows[0]]; rows = rows.slice(1); }
    var original = rows.length, removedEmpty = 0, removedDup = 0;
    if (opts.remove_empty_rows !== false) {
      var kept = rows.filter(function (r) { return r.some(function (c) { return c !== "" && c !== null; }); });
      removedEmpty = rows.length - kept.length; rows = kept;
    }
    if (opts.remove_duplicates) {
      var seen = {}, out = [];
      rows.forEach(function (r) { var k = JSON.stringify(r); if (!seen[k]) { seen[k] = 1; out.push(r); } });
      removedDup = rows.length - out.length; rows = out;
    }
    return {
      rows: header.concat(rows),
      summary: { rows_before: original, rows_after: rows.length, removed_empty: removedEmpty, removed_duplicates: removedDup }
    };
  }

  // Estilos: nombres de LibreOffice o de Word en inglés -> estilo integrado de Word.
  var STYLE_ALIASES = { textbody: "Normal", bodytext: "Normal", default: "Normal", defaultparagraphstyle: "Normal", standard: "Normal" };

  function builtInStyle(name, enumObj) {
    var key = String(name).toLowerCase().replace(/[\s_-]/g, "");
    if (STYLE_ALIASES[key]) key = STYLE_ALIASES[key].toLowerCase();
    if (!enumObj) return null;
    for (var k in enumObj) {
      if (Object.prototype.hasOwnProperty.call(enumObj, k) && k.toLowerCase() === key) return enumObj[k];
    }
    return null;
  }

  function padRows(rows) {
    var width = rows.reduce(function (w, r) { return Math.max(w, r.length); }, 0);
    return {
      width: width,
      rows: rows.map(function (r) {
        var out = r.map(function (v) { return v === undefined ? null : v; });
        while (out.length < width) out.push(null);
        return out;
      })
    };
  }

  function toFormulaValue(v) {
    if (v === null || v === undefined) return null;
    if (typeof v === "boolean") return v ? "TRUE" : "FALSE";
    return v;
  }

  var CHART_TYPES = { column: "ColumnClustered", bar: "BarClustered", line: "Line", pie: "Pie", area: "Area", scatter: "XYScatter" };

  function slideTitleShape(shapes) {
    var title = null;
    shapes.forEach(function (s) {
      if (!title && /(title|t[ií]tulo|titre|titel)/i.test(s.name) && !/(sub)/i.test(s.name)) title = s;
    });
    return title;
  }

  // ----------------------------------------------------------------- Word
  function wordParagraphs(ctx) {
    var ps = ctx.document.body.paragraphs;
    ps.load("items/text,items/style,items/tableNestingLevel");
    return ps;
  }

  function applyWordStyle(par, style) {
    var bi = builtInStyle(style, root.Word && (root.Word.BuiltInStyleName || root.Word.Style));
    if (bi !== null && bi !== undefined) par.styleBuiltIn = bi; else par.style = style;
  }

  var word = {
    writer_read: function (ctx, inp) {
      if (inp.scope === "selection") {
        var sel = ctx.document.getSelection(); sel.load("text");
        return ctx.sync().then(function () { return { selection: sel.text }; });
      }
      var ps = wordParagraphs(ctx);
      return ctx.sync().then(function () {
        var start = inp.start || 0, limit = inp.limit || 400, items = [];
        ps.items.slice(start, start + limit).forEach(function (p, j) {
          var it = { i: start + j, style: p.style, text: p.text };
          if (p.tableNestingLevel > 0) it.in_table = true;
          items.push(it);
        });
        var out = { total_paragraphs: ps.items.length, paragraphs: items };
        if (start + limit < ps.items.length) out.note = "Hay más párrafos; usa start=" + (start + limit) + " para seguir.";
        return out;
      });
    },
    writer_insert_text: function (ctx, inp) {
      var lines = String(inp.text).split(/\r?\n/), pos = inp.position || "cursor", body = ctx.document.body;
      var inserted = [];
      if (pos === "start") {
        for (var i = lines.length - 1; i >= 0; i--) inserted.unshift(body.insertParagraph(lines[i], "Start"));
      } else if (pos === "end") {
        lines.forEach(function (l) { inserted.push(body.insertParagraph(l, "End")); });
      } else {
        var sel = ctx.document.getSelection();
        var range = sel.insertText(lines.join("\n"), pos === "replace_selection" ? "Replace" : "End");
        if (inp.paragraph_style) {
          var rp = range.paragraphs; rp.load("items");
          return ctx.sync().then(function () {
            rp.items.forEach(function (p) { applyWordStyle(p, inp.paragraph_style); });
            return ctx.sync();
          }).then(function () { return { inserted_paragraphs: lines.length, chars: inp.text.length }; });
        }
      }
      if (inp.paragraph_style) inserted.forEach(function (p) { applyWordStyle(p, inp.paragraph_style); });
      return ctx.sync().then(function () { return { inserted_paragraphs: lines.length, chars: inp.text.length }; });
    },
    writer_replace_paragraphs: function (ctx, inp) {
      var ps = wordParagraphs(ctx);
      return ctx.sync().then(function () {
        var done = 0;
        inp.changes.forEach(function (c) {
          var p = ps.items[c.index];
          if (p) { p.insertText(c.text, "Replace"); done++; }
        });
        return ctx.sync().then(function () { return { replaced: done }; });
      });
    },
    writer_find_replace: function (ctx, inp) {
      if (inp.regex) {
        var re = new RegExp(inp.search, inp.match_case ? "g" : "gi");
        var ps = wordParagraphs(ctx);
        return ctx.sync().then(function () {
          var count = 0;
          ps.items.forEach(function (p) {
            var m = p.text.match(re);
            if (m) { count += m.length; p.insertText(p.text.replace(re, inp.replace), "Replace"); }
          });
          return ctx.sync().then(function () {
            return { replacements: count, note: "Con expresión regular se reescribe el párrafo completo; puede perder formato dentro del párrafo." };
          });
        });
      }
      var results = ctx.document.body.search(inp.search, { matchCase: !!inp.match_case });
      results.load("items");
      return ctx.sync().then(function () {
        results.items.forEach(function (r) { r.insertText(inp.replace, "Replace"); });
        return ctx.sync().then(function () { return { replacements: results.items.length }; });
      });
    },
    writer_apply_style: function (ctx, inp) {
      var ps;
      if (inp.selection || !inp.indexes) { ps = ctx.document.getSelection().paragraphs; ps.load("items"); }
      else ps = wordParagraphs(ctx);
      return ctx.sync().then(function () {
        var targets = (inp.selection || !inp.indexes) ? ps.items : inp.indexes.map(function (i) { return ps.items[i]; }).filter(Boolean);
        targets.forEach(function (p) { applyWordStyle(p, inp.style); });
        return ctx.sync().then(function () { return { styled: targets.length, style: inp.style }; });
      });
    },
    writer_format_text: function (ctx, inp) {
      var ps;
      if (inp.selection || !inp.indexes) ps = null; else ps = wordParagraphs(ctx);
      return ctx.sync().then(function () {
        var targets = ps ? inp.indexes.map(function (i) { return ps.items[i]; }).filter(Boolean) : [ctx.document.getSelection()];
        targets.forEach(function (t) {
          var f = t.font;
          if (inp.bold !== undefined) f.bold = inp.bold;
          if (inp.italic !== undefined) f.italic = inp.italic;
          if (inp.underline !== undefined) f.underline = inp.underline ? "Single" : "None";
          if (inp.font_size !== undefined) f.size = inp.font_size;
          if (inp.font_name) f.name = inp.font_name;
          if (inp.color) f.color = inp.color;
        });
        return ctx.sync().then(function () { return { formatted: targets.length }; });
      });
    },
    writer_list_styles: function (ctx) {
      var api = root.Office && root.Office.context.requirements;
      if (api && api.isSetSupported("WordApi", "1.5")) {
        var styles = ctx.document.getStyles(); styles.load("items/nameLocal,items/type,items/builtIn,items/inUse");
        return ctx.sync().then(function () {
          return {
            styles: styles.items.filter(function (s) { return s.type === "Paragraph"; })
              .map(function (s) { return { name: s.nameLocal, built_in: s.builtIn, in_use: s.inUse }; })
          };
        });
      }
      var enumObj = root.Word && (root.Word.BuiltInStyleName || root.Word.Style) || {};
      return Promise.resolve({ styles: Object.keys(enumObj).map(function (k) { return { name: k, built_in: true }; }),
        note: "Esta versión de Word no permite listar estilos personalizados; estos son los integrados (nombres en inglés)." });
    },
    writer_insert_table: function (ctx, inp) {
      var p = padRows(inp.rows), values = p.rows.map(function (r) { return r.map(function (v) { return v === null ? "" : String(v); }); });
      var table;
      if (inp.position === "cursor") {
        var last = ctx.document.getSelection().paragraphs.getLast();
        table = last.insertTable(values.length, p.width, "After", values);
      } else {
        table = ctx.document.body.insertTable(values.length, p.width, "End", values);
      }
      table.headerRowCount = 1;
      if (inp.caption) {
        var cap = table.insertParagraph(inp.caption, "Before");
        applyWordStyle(cap, "Caption");
      }
      return ctx.sync().then(function () { return { rows: values.length, columns: p.width }; });
    }
  };

  // ---------------------------------------------------------------- Excel
  function sheetOf(ctx, name) {
    return name ? ctx.workbook.worksheets.getItem(name) : ctx.workbook.worksheets.getActiveWorksheet();
  }

  function rangeOf(ctx, sheet, ref) {
    if (ref === "used") return sheet.getUsedRange(true);
    if (ref === "selection") return ctx.workbook.getSelectedRange();
    return sheet.getRange(ref);
  }

  function fill2d(rows, cols, v) {
    var out = [];
    for (var r = 0; r < rows; r++) { var row = []; for (var c = 0; c < cols; c++) row.push(v); out.push(row); }
    return out;
  }

  var excel = {
    calc_info: function (ctx) {
      var sheets = ctx.workbook.worksheets; sheets.load("items/name");
      var active = ctx.workbook.worksheets.getActiveWorksheet(); active.load("name");
      var sel = ctx.workbook.getSelectedRange(); sel.load("address");
      return ctx.sync().then(function () {
        var used = sheets.items.map(function (s) { var u = s.getUsedRangeOrNullObject(true); u.load("address"); return u; });
        return ctx.sync().then(function () {
          return {
            sheets: sheets.items.map(function (s, i) { return { name: s.name, used_range: used[i].isNullObject ? "" : stripSheet(used[i].address) }; }),
            active_sheet: active.name,
            selection: stripSheet(sel.address)
          };
        });
      });
    },
    calc_read_range: function (ctx, inp) {
      var sheet = sheetOf(ctx, inp.sheet), rng = rangeOf(ctx, sheet, inp.range);
      rng.load("rowCount,columnCount,address");
      return ctx.sync().then(function () {
        var max = inp.max_cells || 2000, rows = rng.rowCount, cols = rng.columnCount, note = null, target = rng;
        if (rows * cols > max) {
          rows = Math.max(1, Math.floor(max / cols));
          target = rng.getCell(0, 0).getResizedRange(rows - 1, cols - 1);
          note = "Rango recortado a " + rows + " filas; lee el resto por partes.";
        }
        target.load("values,formulas,address");
        var ws = target.worksheet; ws.load("name");
        return ctx.sync().then(function () {
          var out = {
            sheet: ws.name, range: stripSheet(target.address),
            values: target.values.map(function (row, r) { return row.map(function (v, c) { return cellOut(v, target.formulas[r][c]); }); })
          };
          if (note) out.note = note;
          return out;
        });
      });
    },
    calc_write_range: function (ctx, inp) {
      var sheet = sheetOf(ctx, inp.sheet), p = padRows(inp.values);
      if (!p.rows.length || !p.width) return Promise.resolve({ written_cells: 0 });
      var rng = sheet.getRange(inp.start_cell).getResizedRange(p.rows.length - 1, p.width - 1);
      rng.formulas = p.rows.map(function (r) { return r.map(toFormulaValue); });
      rng.load("address");
      return ctx.sync().then(function () {
        var n = 0; inp.values.forEach(function (r) { n += r.length; });
        return { written_cells: n, range: stripSheet(rng.address) };
      });
    },
    calc_add_sheet: function (ctx, inp) {
      ctx.workbook.worksheets.add(inp.name);
      return ctx.sync().then(function () { return { sheet: inp.name }; });
    },
    calc_format_range: function (ctx, inp) {
      var rng = rangeOf(ctx, sheetOf(ctx, inp.sheet), inp.range);
      rng.load("rowCount,columnCount,address");
      return ctx.sync().then(function () {
        if (inp.number_format) rng.numberFormat = fill2d(rng.rowCount, rng.columnCount, inp.number_format);
        if (inp.bold !== undefined) rng.format.font.bold = inp.bold;
        if (inp.background) rng.format.fill.color = inp.background;
        if (inp.autofit) rng.format.autofitColumns();
        return ctx.sync().then(function () { return { formatted: stripSheet(rng.address) }; });
      });
    },
    calc_sort: function (ctx, inp) {
      var rng = rangeOf(ctx, sheetOf(ctx, inp.sheet), inp.range);
      rng.load("columnIndex,address");
      return ctx.sync().then(function () {
        var key = typeof inp.column === "number" ? inp.column :
          (/^\d+$/.test(String(inp.column)) ? parseInt(inp.column, 10) : colToIndex(inp.column) - rng.columnIndex);
        rng.sort.apply([{ key: key, ascending: !inp.descending }], false, inp.has_header !== false);
        return ctx.sync().then(function () { return { sorted: stripSheet(rng.address) }; });
      });
    },
    calc_clean_range: function (ctx, inp) {
      var rng = rangeOf(ctx, sheetOf(ctx, inp.sheet), inp.range);
      rng.load("values,formulas,rowCount,columnCount");
      return ctx.sync().then(function () {
        var res = cleanRows(rng.values, rng.formulas, inp);
        rng.clear("Contents");
        if (res.rows.length) {
          var target = rng.getCell(0, 0).getResizedRange(res.rows.length - 1, rng.columnCount - 1);
          target.formulas = res.rows.map(function (r) { return r.map(function (v) { return v === "" ? null : toFormulaValue(v); }); });
        }
        return ctx.sync().then(function () { return res.summary; });
      });
    },
    calc_create_chart: function (ctx, inp) {
      var sheet = sheetOf(ctx, inp.sheet), data = sheet.getRange(inp.data_range);
      var chart = sheet.charts.add(CHART_TYPES[inp.chart_type] || "ColumnClustered", data, "Auto");
      if (inp.title) chart.title.text = inp.title;
      if (inp.name) chart.name = inp.name;
      if (inp.anchor_cell) chart.setPosition(inp.anchor_cell);
      chart.load("name");
      return ctx.sync().then(function () { return { chart: chart.name, anchor: inp.anchor_cell || "" }; });
    }
  };

  // ----------------------------------------------------------- PowerPoint
  var TEXT_TYPES = { GeometricShape: 1, TextBox: 1, Placeholder: 1, Unsupported: 1 };

  function loadSlideTexts(ctx, slide) {
    var shapes = slide.shapes; shapes.load("items/name,items/type,items/id");
    return ctx.sync().then(function () {
      var withText = shapes.items.filter(function (s) { return TEXT_TYPES[s.type]; });
      withText.forEach(function (s) { s.textFrame.textRange.load("text"); });
      return ctx.sync().then(function () { return withText; }, function () {
        // Alguna forma no tiene texto: se cargan una por una y se omiten las que fallan.
        var ok = [], chain = Promise.resolve();
        withText.forEach(function (s) {
          chain = chain.then(function () {
            var tr = slide.shapes.getItem(s.id).textFrame.textRange; tr.load("text");
            return ctx.sync().then(function () { ok.push({ name: s.name, id: s.id, textFrame: { textRange: tr } }); }, function () {});
          });
        });
        return chain.then(function () { return ok; });
      });
    });
  }

  function slideInfo(i, shapes) {
    var title = slideTitleShape(shapes), info = { index: i, title: "", texts: [] };
    shapes.forEach(function (s) {
      var text = s.textFrame.textRange.text;
      if (s === title) info.title = text; else if (text) info.texts.push(text);
    });
    return info;
  }

  function fillSlide(ctx, slide, spec) {
    return loadSlideTexts(ctx, slide).then(function (shapes) {
      var title = slideTitleShape(shapes) || shapes[0];
      var others = shapes.filter(function (s) { return s !== title; });
      if (spec.title !== undefined && title) title.textFrame.textRange.text = spec.title;
      var body = spec.bullets ? spec.bullets.join("\n") : spec.subtitle;
      if (body !== undefined && body !== null) {
        if (others[0]) others[0].textFrame.textRange.text = body;
        else slide.shapes.addTextBox(body, { left: 60, top: 140, width: 600, height: 300 });
      }
      return ctx.sync();
    });
  }

  var LAYOUT_PATTERNS = {
    title: [/^(title slide|diapositiva de t[ií]tulo)$/i, 0],
    title_content: [/(title and content|t[ií]tulo y (objetos|contenido))/i, 1],
    title_only: [/(title only|s[oó]lo (el )?t[ií]tulo)/i, 5]
  };

  var ppt = {
    impress_read: function (ctx) {
      var slides = ctx.presentation.slides; slides.load("items");
      return ctx.sync().then(function () {
        var out = [], chain = Promise.resolve();
        slides.items.forEach(function (slide, i) {
          chain = chain.then(function () { return loadSlideTexts(ctx, slide); })
            .then(function (shapes) { out.push(slideInfo(i, shapes)); });
        });
        return chain.then(function () { return { slides: out }; });
      });
    },
    impress_add_slides: function (ctx, inp) {
      var masters = ctx.presentation.slideMasters; masters.load("items/id");
      return ctx.sync().then(function () {
        var master = masters.items[0], layouts = master.layouts; layouts.load("items/name,items/id");
        return ctx.sync().then(function () {
          var added = [], notes = false, chain = Promise.resolve();
          inp.slides.forEach(function (spec) {
            var kind = spec.layout || (spec.bullets ? "title_content" : "title");
            var pat = LAYOUT_PATTERNS[kind] || LAYOUT_PATTERNS.title_content;
            var layout = layouts.items.filter(function (l) { return pat[0].test(l.name); })[0] || layouts.items[pat[1]] || layouts.items[0];
            if (spec.notes) notes = true;
            chain = chain.then(function () {
              ctx.presentation.slides.add({ slideMasterId: master.id, layoutId: layout.id });
              var slides = ctx.presentation.slides; slides.load("items");
              return ctx.sync().then(function () {
                var slide = slides.items[slides.items.length - 1];
                return fillSlide(ctx, slide, spec).then(function () { added.push(slides.items.length - 1); return slide; });
              });
            });
          });
          return chain.then(function () {
            var out = { added_indexes: added };
            var moveNote = null;
            if (inp.position !== undefined && inp.position !== null) {
              moveNote = "Las diapositivas quedaron al final; muévelas si hace falta.";
              var req = root.Office && root.Office.context.requirements;
              if (req && req.isSetSupported("PowerPointApi", "1.8")) {
                var slides = ctx.presentation.slides; slides.load("items");
                return ctx.sync().then(function () {
                  added.forEach(function (idx, j) { slides.items[idx].moveTo(inp.position + j); });
                  return ctx.sync();
                }).then(function () {
                  out.added_indexes = added.map(function (_, j) { return inp.position + j; });
                  if (notes) out.note = "Las notas del orador no se pueden escribir desde el complemento.";
                  return out;
                });
              }
            }
            var n = [];
            if (moveNote) n.push(moveNote);
            if (notes) n.push("Las notas del orador no se pueden escribir desde el complemento.");
            if (n.length) out.note = n.join(" ");
            return out;
          });
        });
      });
    },
    impress_update_slide: function (ctx, inp) {
      var slides = ctx.presentation.slides; slides.load("items");
      return ctx.sync().then(function () {
        var slide = slides.items[inp.index];
        if (!slide) throw new Error("No existe la diapositiva " + inp.index + " (hay " + slides.items.length + ").");
        return fillSlide(ctx, slide, { title: inp.title, bullets: inp.bullets }).then(function () {
          var out = { updated: inp.index };
          if (inp.notes) out.note = "Las notas del orador no se pueden cambiar desde el complemento.";
          return out;
        });
      });
    },
    impress_delete_slides: function (ctx, inp) {
      var slides = ctx.presentation.slides; slides.load("items");
      return ctx.sync().then(function () {
        var total = slides.items.length;
        var idx = inp.indexes.filter(function (i, k, all) { return i < total && all.indexOf(i) === k; }).sort(function (a, b) { return b - a; });
        idx.forEach(function (i) { slides.items[i].delete(); });
        return ctx.sync().then(function () { return { deleted: idx.slice().sort(function (a, b) { return a - b; }), total_slides: total - idx.length }; });
      });
    }
  };

  // ------------------------------------------------------------ despacho
  var HOSTS = { writer: "Word", calc: "Excel", impress: "PowerPoint" };
  var TABLES = { Word: word, Excel: excel, PowerPoint: ppt };

  function runOn(app, fn) {
    var ns = root[app];
    if (!ns || !ns.run) throw new Error("Office.js de " + app + " no está disponible.");
    return ns.run(fn);
  }

  // Ejecuta una acción. Devuelve siempre {ok, output|error}.
  function ejecutar(currentApp, name, input) {
    var prefix = String(name).split("_")[0], app = HOSTS[prefix];
    if (!app || !TABLES[app][name]) return Promise.resolve({ ok: false, error: "Acción no disponible en Microsoft Office: " + name });
    if (app !== currentApp) {
      return Promise.resolve({ ok: false, error: "La acción " + name + " es para " + app + ", pero el documento abierto es de " + currentApp + "." });
    }
    try {
      return Promise.resolve(runOn(app, function (ctx) { return TABLES[app][name](ctx, input || {}); }))
        .then(function (out) { return { ok: true, output: out }; },
              function (e) { return { ok: false, error: (e && (e.message || e.code)) || String(e) }; });
    } catch (e) {
      return Promise.resolve({ ok: false, error: e.message || String(e) });
    }
  }

  var api = {
    ejecutar: ejecutar, acciones: function () { return Object.keys(word).concat(Object.keys(excel), Object.keys(ppt)); },
    _test: { colToIndex: colToIndex, parseCell: parseCell, cleanRows: cleanRows, builtInStyle: builtInStyle, padRows: padRows, slideTitleShape: slideTitleShape, stripSheet: stripSheet, cellOut: cellOut }
  };
  root.OfiAcciones = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);

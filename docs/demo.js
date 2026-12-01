/* Client-side preview of relseed. Generation here uses a JS PRNG, so rows
   will not match the Python CLI for the same seed — the safety rules do. */
(function () {
  "use strict";

  var FIRST = ["Ada","Alex","Amira","Anil","Anna","Ben","Blake","Camila","Chen","Chloe","Dana","Diego","Elena","Ethan","Farid","Fatima","Grace","Hassan","Hiro","Ines","Ivan","Jade","Jamal","June","Kai","Kenji","Leila","Leo","Luca","Maya","Mei","Mateo","Nina","Noor","Omar","Olivia","Priya","Quinn","Rosa","Rafiq","Sam","Sofia","Tara","Uma","Victor","Wei","Yasmin","Yuki","Zara"];
  var LAST = ["Abbott","Ali","Alvarez","Baker","Chen","Cruz","Das","Diaz","Evans","Farah","Garcia","Hassan","Hernandez","Ito","Khan","Kim","Lee","Lopez","Martin","Miller","Nguyen","Okafor","Patel","Perez","Rahman","Reyes","Rossi","Sato","Shah","Silva","Singh","Smith","Tan","Torres","Walker","Wang","Williams","Zhang"];
  var COMPANIES = ["Example Labs","Sample Works","Northbridge Goods","Cedar & Pine","Harborline Supply","Maple Court Studio","Riverbend Tools","Silver Oak Trading","Blue Lamp Co","Fieldstone Analytics"];
  var STEMS = ["Oak","Maple","Pine","Cedar","Elm","Example","Sample","Harbor","River","Market","Garden","Summit"];
  var SUFFIXES = ["Street","Avenue","Road","Lane","Way","Drive"];
  var CITIES = ["Exampleville","Sampleton","Demo Falls","Testbury","Fauxridge","Cedarbrook","Maplehaven","Harborfield","Pinecrest","Riverbend"];
  var STATES = ["California","Texas","New York","Washington","Colorado","Massachusetts","Illinois","Georgia","Oregon","Minnesota"];
  var STATE_ABBR = ["CA","TX","NY","WA","CO","MA","IL","GA","OR","MN"];
  var COUNTRIES = ["United States","Canada","United Kingdom","Germany","France","India","Japan","Australia","Brazil","Mexico"];
  var WORDS = ["alpha","amber","basin","cedar","cobalt","ember","field","grove","harbor","lumen","maple","olive","paper","quartz","river","silver","timber","willow","sample","example","demo","fixture","seed"];
  var DOMAINS = ["example.com","example.org","example.net"];

  var EXAMPLE_YAML = [
    "version: 1",
    "seed: 42",
    "tables:",
    "  customers:",
    "    rows: 6",
    "    fields:",
    "      id: {type: id}",
    "      name: {type: name}",
    "      email: {type: email, unique: true}",
    "      phone: {type: phone, nullable: 0.15}",
    "      status:",
    "        type: enum",
    "        values: [active, paused, closed]",
    "        weights: [0.7, 0.2, 0.1]",
    "      signup_date:",
    "        type: date",
    "        min: 2022-01-01",
    "        max: 2026-11-30",
    "  orders:",
    "    rows: 10",
    "    fields:",
    "      id: {type: id}",
    "      customer_id: {type: fk, table: customers, field: id}",
    "      total: {type: decimal, min: 9.99, max: 249.99, precision: 2}",
    "      ordered_at: {type: datetime, min: 2024-01-01, max: 2026-11-30}"
  ].join("\n");

  var ALIASES = {
    integer: "int", number: "float", choice: "enum", category: "enum",
    boolean: "bool", full_name: "name", fullname: "name", firstname: "first_name",
    lastname: "last_name", tel: "phone", telephone: "phone", foreign_key: "fk",
    ref: "fk", constant: "const", str: "string", ip: "ipv4", timestamp: "datetime"
  };

  /* ---- tiny YAML subset parser (maps, lists, scalars, comments) ---- */
  function parseYaml(text) {
    var lines = text.replace(/\t/g, "  ").split(/\r?\n/);
    var i = 0;

    function indentOf(line) {
      var m = /^( *)/.exec(line);
      return m ? m[1].length : 0;
    }
    function stripComment(line) {
      var out = "", inS = false, inD = false;
      for (var k = 0; k < line.length; k++) {
        var ch = line[k];
        if (ch === "'" && !inD) inS = !inS;
        else if (ch === '"' && !inS && line[k - 1] !== "\\") inD = !inD;
        else if (ch === "#" && !inS && !inD) break;
        out += ch;
      }
      return out;
    }
    function parseScalar(raw) {
      raw = raw.trim();
      if (raw === "" || raw === "~" || raw === "null") return null;
      if (raw === "true" || raw === "True") return true;
      if (raw === "false" || raw === "False") return false;
      if ((raw[0] === '"' && raw[raw.length - 1] === '"') || (raw[0] === "'" && raw[raw.length - 1] === "'")) {
        return raw.slice(1, -1);
      }
      if (raw[0] === "[" && raw[raw.length - 1] === "]") {
        return splitFlow(raw.slice(1, -1)).map(parseScalar);
      }
      if (raw[0] === "{" && raw[raw.length - 1] === "}") {
        var obj = {};
        splitFlow(raw.slice(1, -1)).forEach(function (part) {
          var ix = part.indexOf(":");
          if (ix === -1) return;
          obj[part.slice(0, ix).trim()] = parseScalar(part.slice(ix + 1));
        });
        return obj;
      }
      if (/^[+-]?\d+$/.test(raw)) return parseInt(raw, 10);
      if (/^[+-]?\d+\.\d+$/.test(raw)) return parseFloat(raw);
      return raw;
    }
    function splitFlow(inner) {
      var parts = [], buf = "", depth = 0, inS = false, inD = false;
      for (var k = 0; k < inner.length; k++) {
        var ch = inner[k];
        if (ch === "'" && !inD) inS = !inS;
        else if (ch === '"' && !inS) inD = !inD;
        else if (!inS && !inD) {
          if (ch === "[" || ch === "{") depth++;
          if (ch === "]" || ch === "}") depth--;
          if (ch === "," && depth === 0) {
            if (buf.trim()) parts.push(buf.trim());
            buf = "";
            continue;
          }
        }
        buf += ch;
      }
      if (buf.trim()) parts.push(buf.trim());
      return parts;
    }
    function parseBlock(minIndent) {
      var result = undefined;
      function ensure(type) {
        if (result === undefined) result = type === "seq" ? [] : {};
        return result;
      }
      while (i < lines.length) {
        var rawLine = lines[i];
        var cut = stripComment(rawLine);
        if (!cut.trim()) { i++; continue; }
        var ind = indentOf(cut);
        if (ind < minIndent) break;
        var body = cut.trim();
        i++;
        if (body.indexOf("- ") === 0 || body === "-") {
          var seq = ensure("seq");
          var rest = body === "-" ? "" : body.slice(2).trim();
          if (rest && rest.indexOf(":") !== -1 && rest[rest.length - 1] !== ":") {
            var item = {};
            var ix = rest.indexOf(":");
            var k = rest.slice(0, ix).trim();
            var v = rest.slice(ix + 1).trim();
            item[k] = v === "" ? parseBlock(ind + 1) : parseScalar(v);
            var more = parseBlock(ind + 1);
            if (more && typeof more === "object" && !Array.isArray(more)) {
              Object.keys(more).forEach(function (key) { item[key] = more[key]; });
            }
            seq.push(item);
          } else if (rest === "" || rest.endsWith(":")) {
            seq.push(parseBlock(ind + 1));
          } else {
            seq.push(parseScalar(rest));
          }
        } else {
          var map = ensure("map");
          var colon = body.indexOf(":");
          if (colon === -1) throw new Error("YAML: expected a key on: " + body);
          var key = body.slice(0, colon).trim();
          var val = body.slice(colon + 1).trim();
          if (val === "") {
            map[key] = parseBlock(ind + 1);
            if (map[key] === undefined) map[key] = null;
          } else {
            map[key] = parseScalar(val);
          }
        }
      }
      return result;
    }
    i = 0;
    var doc = parseBlock(0);
    return doc === undefined ? {} : doc;
  }

  function parseSchemaText(text, format) {
    var trimmed = text.trim();
    if (!trimmed) throw new Error("Schema is empty.");
    var data;
    if (format === "json" || trimmed.charAt(0) === "{") {
      data = JSON.parse(trimmed);
    } else {
      data = parseYaml(trimmed);
    }
    if (!data || !data.tables) throw new Error("Schema must have a tables mapping.");
    return data;
  }

  /* ---- generator ---- */
  function mulberry32(a) {
    return function () {
      a |= 0;
      a = (a + 0x6D2B79F5) | 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function tableSeed(master, name) {
    var s = String(master) + ":" + name, h = 2166136261;
    for (var i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }
  function pick(rng, arr) { return arr[Math.floor(rng() * arr.length)]; }
  function randint(rng, lo, hi) { return lo + Math.floor(rng() * (hi - lo + 1)); }
  function pad(n, w) { return String(n).padStart(w, "0"); }
  function slug(value) { return String(value).toLowerCase().replace(/[^a-z0-9]+/g, ""); }
  function typeOf(spec) {
    var t = typeof spec === "string" ? spec : (spec && spec.type);
    if (!t) throw new Error("A field is missing a type.");
    t = String(t).toLowerCase();
    return ALIASES[t] || t;
  }
  function fieldSpec(spec) { return typeof spec === "string" ? { type: spec } : (spec || {}); }

  function toDate(value, fallback) {
    if (value == null) return fallback;
    var s = String(value).slice(0, 10);
    var d = new Date(s + "T00:00:00");
    if (isNaN(d.getTime())) throw new Error("Invalid date: " + value);
    return d;
  }
  function isoDate(d) {
    return d.getFullYear() + "-" + pad(d.getMonth() + 1, 2) + "-" + pad(d.getDate(), 2);
  }
  function isoDateTime(d) {
    return isoDate(d) + " " + pad(d.getHours(), 2) + ":" + pad(d.getMinutes(), 2) + ":" + pad(d.getSeconds(), 2);
  }

  function drawValue(kind, spec, rng, rowIndex, parents) {
    switch (kind) {
      case "id":
        return (spec.start || 1) + rowIndex * (spec.step || 1);
      case "uuid": {
        var bytes = [];
        for (var i = 0; i < 16; i++) bytes.push(Math.floor(rng() * 256));
        bytes[6] = (bytes[6] & 0x0f) | 0x40;
        bytes[8] = (bytes[8] & 0x3f) | 0x80;
        var hex = bytes.map(function (b) { return pad(b.toString(16), 2); }).join("");
        return hex.slice(0, 8) + "-" + hex.slice(8, 12) + "-" + hex.slice(12, 16) + "-" + hex.slice(16, 20) + "-" + hex.slice(20);
      }
      case "bool":
        return rng() < (spec.p_true == null ? 0.5 : Number(spec.p_true));
      case "int":
        return randint(rng, spec.min == null ? 0 : Number(spec.min), spec.max == null ? 100 : Number(spec.max));
      case "float": {
        var lo = spec.min == null ? 0 : Number(spec.min);
        var hi = spec.max == null ? 1 : Number(spec.max);
        var n = lo + rng() * (hi - lo);
        return spec.precision != null ? Number(n.toFixed(spec.precision)) : n;
      }
      case "decimal": {
        var p = spec.precision == null ? 2 : Number(spec.precision);
        var a = spec.min == null ? 0 : Number(spec.min);
        var b = spec.max == null ? 1000 : Number(spec.max);
        return Number((a + rng() * (b - a)).toFixed(p));
      }
      case "enum": {
        var values = spec.values || [];
        if (!values.length) throw new Error("enum requires values");
        if (spec.weights && spec.weights.length === values.length) {
          var total = 0;
          spec.weights.forEach(function (w) { total += Number(w); });
          var r = rng() * total, acc = 0;
          for (var w = 0; w < values.length; w++) {
            acc += Number(spec.weights[w]);
            if (r <= acc) return values[w];
          }
          return values[values.length - 1];
        }
        return pick(rng, values);
      }
      case "first_name": return pick(rng, FIRST);
      case "last_name": return pick(rng, LAST);
      case "name": return pick(rng, FIRST) + " " + pick(rng, LAST);
      case "email":
        return slug(pick(rng, FIRST)) + "." + slug(pick(rng, LAST)) + randint(rng, 1, 9999) + "@" + pick(rng, DOMAINS);
      case "phone": {
        var ex = 10 + randint(rng, 0, 9);
        var st = randint(rng, 0, 9999);
        var fmt = (spec.format || "e164").toLowerCase();
        if (fmt === "national" || fmt === "paren" || fmt === "us") return "(555) " + pad(ex, 3) + "-" + pad(st, 4);
        if (fmt === "dash" || fmt === "hyphen") return "555-" + pad(ex, 3) + "-" + pad(st, 4);
        if (fmt === "digits" || fmt === "plain") return "555" + pad(ex, 3) + pad(st, 4);
        return "+1-555-" + pad(ex, 3) + "-" + pad(st, 4);
      }
      case "date": {
        var d0 = toDate(spec.min, new Date("2020-01-01T00:00:00"));
        var d1 = toDate(spec.max, new Date("2026-12-31T00:00:00"));
        var days = Math.round((d1 - d0) / 86400000);
        var d = new Date(d0.getTime());
        d.setDate(d.getDate() + randint(rng, 0, Math.max(days, 0)));
        return isoDate(d);
      }
      case "datetime": {
        var t0 = toDate(spec.min, new Date("2020-01-01T00:00:00"));
        var t1 = spec.max ? new Date(String(spec.max).replace(" ", "T")) : new Date("2026-12-31T23:59:59");
        if (isNaN(t1.getTime())) t1 = new Date("2026-12-31T23:59:59");
        var span = Math.max(0, t1.getTime() - t0.getTime());
        return isoDateTime(new Date(t0.getTime() + Math.floor(rng() * (span + 1))));
      }
      case "string":
      case "text": {
        var minL = spec.min_length != null ? spec.min_length : (kind === "text" ? 24 : 6);
        var maxL = spec.max_length != null ? spec.max_length : (kind === "text" ? 72 : 16);
        var len = randint(rng, minL, maxL);
        var parts = [];
        while (parts.join(" ").length < len) parts.push(pick(rng, WORDS));
        return parts.join(" ").slice(0, len).trim();
      }
      case "company": return pick(rng, COMPANIES);
      case "street": return randint(rng, 10, 9999) + " " + pick(rng, STEMS) + " " + pick(rng, SUFFIXES);
      case "city": return pick(rng, CITIES);
      case "state": return pick(rng, STATES);
      case "state_abbr": return pick(rng, STATE_ABBR);
      case "country": return pick(rng, COUNTRIES);
      case "zip": return pad(randint(rng, 1, 499), 5);
      case "address":
        return drawValue("street", {}, rng, rowIndex, parents) + ", " +
          pick(rng, CITIES) + ", " + pick(rng, STATE_ABBR) + " " + pad(randint(rng, 1, 499), 5);
      case "url": return "https://" + pick(rng, DOMAINS) + "/" + pick(rng, WORDS) + "/" + randint(rng, 1, 999);
      case "ipv4": {
        var nets = ["192.0.2.", "198.51.100.", "203.0.113."];
        return pick(rng, nets) + randint(rng, 0, 255);
      }
      case "const": return spec.value;
      case "fk": {
        var rows = parents[spec.table] || [];
        var col = spec.field;
        var candidates = rows.map(function (r) { return r[col]; }).filter(function (v) { return v != null; });
        if (!candidates.length) throw new Error("Foreign key " + spec.table + "." + col + " has no values.");
        return pick(rng, candidates);
      }
      default:
        throw new Error("Unknown type: " + kind);
    }
  }

  function topoTables(tables) {
    var pending = {}, names = Object.keys(tables);
    names.forEach(function (n) { pending[n] = []; });
    names.forEach(function (n) {
      var fields = (tables[n] && tables[n].fields) || {};
      Object.keys(fields).forEach(function (fn) {
        var spec = fieldSpec(fields[fn]);
        if (typeOf(spec) === "fk" && spec.table) pending[n].push(spec.table);
      });
    });
    var ordered = [], remaining = names.slice();
    while (remaining.length) {
      var ready = remaining.filter(function (n) {
        return pending[n].every(function (p) { return remaining.indexOf(p) === -1; });
      });
      if (!ready.length) throw new Error("Foreign-key cycle among tables.");
      var name = ready[0];
      ordered.push(name);
      remaining = remaining.filter(function (n) { return n !== name; });
    }
    return ordered;
  }

  function generate(schema, seedOverride) {
    var seed = seedOverride != null && seedOverride !== "" ? Number(seedOverride) : (schema.seed != null ? Number(schema.seed) : 42);
    var tables = schema.tables;
    var order = topoTables(tables);
    var out = {};
    order.forEach(function (name) {
      var def = tables[name] || {};
      var fields = def.fields || {};
      var count = def.rows == null ? 10 : Number(def.rows);
      if (count > 500) count = 500; // keep the browser preview modest
      var rng = mulberry32(tableSeed(seed, name));
      var seen = {};
      var rows = [];
      for (var r = 0; r < count; r++) {
        var row = {};
        Object.keys(fields).forEach(function (fname) {
          var spec = fieldSpec(fields[fname]);
          var kind = typeOf(spec);
          var nullable = Number(spec.nullable || 0);
          if (nullable > 1) nullable = nullable / 100;
          if (nullable && rng() < nullable) {
            row[fname] = null;
            return;
          }
          var unique = !!spec.unique;
          if (!seen[fname]) seen[fname] = {};
          var value, ok = false;
          for (var attempt = 0; attempt < 400; attempt++) {
            value = drawValue(kind, spec, rng, r, out);
            if (!unique || !seen[fname][String(value)]) { ok = true; break; }
          }
          if (!ok) throw new Error("Could not produce a unique value for " + fname + ".");
          if (unique) seen[fname][String(value)] = true;
          row[fname] = value;
        });
        rows.push(row);
      }
      out[name] = rows;
    });
    return out;
  }

  /* ---- leak check (pattern-only; no source file on this page) ---- */
  var EMAIL_RE = /[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}/gi;
  var NANP_RE = /(?:\+?1[\s\-.]?)?\(?([2-9]\d{2})\)?[\s\-.]?([2-9]\d{2})[\s\-.]?(\d{4})/g;
  var FAKE_RE = /(?:\+?1[\s\-.]?)?\(?555\)?[\s\-.]?(01\d)[\s\-.]?(\d{4})/g;
  var RESERVED = { "example.com": 1, "example.org": 1, "example.net": 1, "example.edu": 1, "localhost": 1 };
  var RESERVED_TLD = { example: 1, test: 1, invalid: 1, localhost: 1 };

  function leakCheck(tables) {
    var findings = [];
    Object.keys(tables).forEach(function (tname) {
      tables[tname].forEach(function (row, idx) {
        Object.keys(row).forEach(function (col) {
          if (row[col] == null || row[col] === "") return;
          var text = String(row[col]);
          var m;
          EMAIL_RE.lastIndex = 0;
          while ((m = EMAIL_RE.exec(text))) {
            var domain = m[0].split("@")[1].toLowerCase();
            var tld = domain.split(".").pop();
            if (!RESERVED[domain] && !RESERVED_TLD[tld] && !/\.example$/.test(domain)) {
              findings.push(tname + " row " + (idx + 1) + " " + col + ": email " + m[0] + " uses a non-reserved domain");
            }
          }
          var claimed = [];
          FAKE_RE.lastIndex = 0;
          while ((m = FAKE_RE.exec(text))) claimed.push([m.index, m.index + m[0].length]);
          NANP_RE.lastIndex = 0;
          while ((m = NANP_RE.exec(text))) {
            var overlaps = claimed.some(function (s) { return m.index < s[1] && s[0] < m.index + m[0].length; });
            if (overlaps) continue;
            var area = m[1], ex = m[2], st = m[3];
            var reserved = (area === "555" && ex.indexOf("01") === 0) || (ex === "555" && Number(st) >= 100 && Number(st) <= 199);
            if (!reserved) {
              findings.push(tname + " row " + (idx + 1) + " " + col + ": phone looks like a real NANP number");
            }
          }
        });
      });
    });
    return findings;
  }

  /* ---- UI ---- */
  var state = { tables: null, current: null };

  var $ = function (id) { return document.getElementById(id); };

  function setStatus(id, msg, kind) {
    var el = $(id);
    el.textContent = msg || "";
    el.className = "status" + (kind ? " " + kind : "");
  }

  function loadExample() {
    $("format").value = "yaml";
    $("seed").value = "42";
    $("schema").value = EXAMPLE_YAML;
    setStatus("schema-status", "Example shop schema loaded.", "ok");
  }

  function columnsOf(rows) {
    if (!rows.length) return [];
    return Object.keys(rows[0]);
  }

  function renderTable(name) {
    state.current = name;
    var tabs = $("tabs");
    tabs.innerHTML = "";
    Object.keys(state.tables).forEach(function (t) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = t + " (" + state.tables[t].length + ")";
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", t === name ? "true" : "false");
      btn.addEventListener("click", function () { renderTable(t); });
      tabs.appendChild(btn);
    });
    var rows = state.tables[name] || [];
    var cols = columnsOf(rows);
    var wrap = $("table-wrap");
    if (!rows.length) {
      wrap.innerHTML = "<p class='status'>This table has no rows.</p>";
      return;
    }
    var table = document.createElement("table");
    var thead = document.createElement("thead");
    var trh = document.createElement("tr");
    cols.forEach(function (c) {
      var th = document.createElement("th");
      th.textContent = c;
      trh.appendChild(th);
    });
    thead.appendChild(trh);
    table.appendChild(thead);
    var tbody = document.createElement("tbody");
    rows.forEach(function (row) {
      var tr = document.createElement("tr");
      cols.forEach(function (c) {
        var td = document.createElement("td");
        if (row[c] == null) {
          td.textContent = "null";
          td.className = "null";
        } else {
          td.textContent = String(row[c]);
          td.title = String(row[c]);
        }
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    wrap.innerHTML = "";
    wrap.appendChild(table);
  }

  function download(filename, text) {
    var blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function csvEscape(value) {
    if (value == null) return "";
    var s = String(value);
    if (/[",\n]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
    return s;
  }

  function toCsv(rows) {
    var cols = columnsOf(rows);
    var lines = [cols.join(",")];
    rows.forEach(function (row) {
      lines.push(cols.map(function (c) { return csvEscape(row[c]); }).join(","));
    });
    return lines.join("\n") + "\n";
  }

  function onGenerate() {
    setStatus("schema-status", "");
    setStatus("preview-status", "");
    try {
      var schema = parseSchemaText($("schema").value, $("format").value);
      var tables = generate(schema, $("seed").value);
      state.tables = tables;
      var first = Object.keys(tables)[0];
      renderTable(first);
      $("download-csv").disabled = false;
      $("download-jsonl").disabled = false;
      $("run-check").disabled = false;
      var total = Object.keys(tables).reduce(function (n, k) { return n + tables[k].length; }, 0);
      setStatus("preview-status", "Generated " + total + " rows across " + Object.keys(tables).length + " table(s).", "ok");
    } catch (err) {
      setStatus("schema-status", err.message || String(err), "error");
    }
  }

  function onCheck() {
    if (!state.tables) return;
    var findings = leakCheck(state.tables);
    if (!findings.length) {
      setStatus("preview-status", "Leak check passed. Emails use reserved domains and phones stay in the 555-01xx style range.", "ok");
    } else {
      setStatus("preview-status", "Leak check failed: " + findings.slice(0, 4).join(" · "), "error");
    }
  }

  $("load-example").addEventListener("click", function () {
    loadExample();
    onGenerate();
  });
  $("generate").addEventListener("click", onGenerate);
  $("run-check").addEventListener("click", onCheck);
  $("download-csv").addEventListener("click", function () {
    if (!state.current || !state.tables) return;
    download(state.current + ".csv", toCsv(state.tables[state.current]));
  });
  $("download-jsonl").addEventListener("click", function () {
    if (!state.current || !state.tables) return;
    var text = state.tables[state.current].map(function (row) { return JSON.stringify(row); }).join("\n") + "\n";
    download(state.current + ".jsonl", text);
  });

  loadExample();
  onGenerate();
})();

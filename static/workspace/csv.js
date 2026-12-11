function parseBankCSV(input) {
  if (input.length > 32e4)
    throw new Error("Choose a CSV file smaller than 300 KB.");
  const table = [];
  let cell = "",
    row = [],
    quoted = false,
    ended = false;
  const pushCell = () => {
    row.push(cell.trim());
    cell = "";
    ended = false;
  };
  const pushRow = () => {
    pushCell();
    if (row.some(Boolean)) table.push(row);
    row = [];
  };
  const s = input.replace(/^\ufeff/, "");
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (quoted) {
      if (c === '"') {
        if (s[i + 1] === '"') {
          cell += '"';
          i++;
        } else {
          quoted = false;
          ended = true;
        }
      } else cell += c;
    } else if (c === '"' && !cell && !ended) quoted = true;
    else if (c === ",") pushCell();
    else if (c === "\r" || c === "\n") {
      if (c === "\r" && s[i + 1] === "\n") i++;
      pushRow();
    } else {
      if (ended && !/\s/.test(c))
        throw new Error(
          "Invalid quoted CSV cell. Check the statement formatting.",
        );
      cell += c;
    }
  }
  if (quoted) throw new Error("Unclosed quoted value in the CSV.");
  pushRow();
  const headers = table.shift()?.map((x) => x.toLowerCase()) || [],
    columns = ["bank_reference", "receipt_id", "amount", "settled_on"];
  if (headers.length !== 4 || !columns.every((h) => headers.includes(h)))
    throw new Error(
      "The four required columns are bank_reference, receipt_id, amount, and settled_on.",
    );
  if (!table.length || table.length > 200)
    throw new Error("Include 1\u2013200 data rows in each import.");
  const seen = /* @__PURE__ */ new Set();
  return table.map((cells, i) => {
    if (cells.length !== 4)
      throw new Error(`Row ${i + 2}: expected four columns.`);
    const [ref, receipt, amount, date] = columns.map(
      (name) => cells[headers.indexOf(name)],
    );
    const normalized = ref.toUpperCase();
    if (
      !/^[A-Z0-9][A-Z0-9/_.-]{5,79}$/.test(normalized) ||
      seen.has(normalized)
    )
      throw new Error(`Row ${i + 2}: invalid or repeated bank reference.`);
    seen.add(normalized);
    if (
      !/^\d+(\.\d{1,2})?$/.test(amount) ||
      Number(amount) <= 0 ||
      Number(amount) > 1e9
    )
      throw new Error(
        `Row ${i + 2}: enter a positive INR amount, without thousands separators.`,
      );
    if (
      !/^\d{4}-\d\d-\d\d$/.test(date) ||
      !Number.isFinite(Date.parse(date)) ||
      new Date(date).toISOString().slice(0, 10) !== date ||
      date > /* @__PURE__ */ new Date().toISOString().slice(0, 10)
    )
      throw new Error(
        `Row ${i + 2}: use a valid, non-future date (YYYY-MM-DD).`,
      );
    return {
      reference: normalized,
      receipt: receipt.toUpperCase(),
      amount: Number(amount),
      settledOn: date,
    };
  });
}
export { parseBankCSV };

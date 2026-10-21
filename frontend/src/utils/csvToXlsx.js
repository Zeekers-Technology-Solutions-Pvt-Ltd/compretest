import * as XLSX from 'xlsx'

// Minimal RFC4180 CSV parser — handles quoted fields (including embedded
// commas, quotes via "", and newlines), which the naive `line.split(',')`
// approach breaks on. Used to turn the backend's CSV templates
// (student/question import) into real .xlsx workbooks client-side, since
// there's no Excel-writing library on the backend (only Python's stdlib
// `csv` module, which only writes CSV) — the backend stays the single
// source of truth for the template content either way.
function parseCsv(text) {
  const rows = []
  let row = []
  let field = ''
  let inQuotes = false

  for (let i = 0; i < text.length; i++) {
    const char = text[i]
    if (inQuotes) {
      if (char === '"') {
        if (text[i + 1] === '"') { field += '"'; i++ }
        else inQuotes = false
      } else {
        field += char
      }
    } else if (char === '"') {
      inQuotes = true
    } else if (char === ',') {
      row.push(field); field = ''
    } else if (char === '\r') {
      // skip — paired \n (if any) ends the row below
    } else if (char === '\n') {
      row.push(field); rows.push(row); row = []; field = ''
    } else {
      field += char
    }
  }
  if (field.length || row.length) { row.push(field); rows.push(row) }
  // Drop a trailing fully-empty row from a file ending in a newline.
  if (rows.length && rows[rows.length - 1].length === 1 && rows[rows.length - 1][0] === '') rows.pop()
  return rows
}

// Downloads `csvText` as a .xlsx file named `filename` (should end in
// .xlsx). `sheetName` defaults to 'Template'.
export function downloadCsvAsXlsx(csvText, filename, sheetName = 'Template') {
  const rows = parseCsv(csvText)
  const ws = XLSX.utils.aoa_to_sheet(rows)
  // Reasonable default column widths so the template is readable on open,
  // rather than every column being crushed to fit the header text.
  ws['!cols'] = (rows[0] || []).map(() => ({ wch: 20 }))
  const wb = XLSX.utils.book_new()
  XLSX.utils.book_append_sheet(wb, ws, sheetName.replace(/[\\/*?:[\]]/g, '').slice(0, 31) || 'Sheet1')
  XLSX.writeFile(wb, filename)
}

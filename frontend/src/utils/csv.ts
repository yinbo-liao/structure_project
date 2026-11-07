/**
 * Shared CSV export helpers.
 *
 * Screens used to build CSV strings by hand. Some of them joined raw values
 * without quoting, so a note containing a comma (or a quote) shifted every
 * following column. Every export now goes through this module: values are
 * always quoted, quotes are doubled, rows are CRLF-terminated and the file is
 * written UTF-8 with a BOM so Excel opens non-ASCII text correctly.
 */

export type CsvValue = string | number | boolean | null | undefined;

/** Quote one CSV cell, doubling embedded quotes. `null`/`undefined` become an empty cell. */
export function escapeCsvCell(value: CsvValue): string {
  return `"${String(value ?? '').replace(/"/g, '""')}"`;
}

/** Build the CSV document text (without a BOM) from a header row and data rows. */
export function buildCsv(headers: CsvValue[], rows: CsvValue[][]): string {
  return [headers, ...rows]
    .map((row) => row.map(escapeCsvCell).join(','))
    .join('\r\n');
}

/** Trigger a browser download of `headers` + `rows` as `filename`. */
export function downloadCsv(filename: string, headers: CsvValue[], rows: CsvValue[][]): void {
  const blob = new Blob(['﻿' + buildCsv(headers, rows)], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.style.visibility = 'hidden';
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  // Revoking synchronously can cancel the download in some browsers; let the click settle first.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

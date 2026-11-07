import { buildCsv, escapeCsvCell } from './csv';

describe('csv helpers', () => {
  test('quotes every cell and doubles embedded quotes', () => {
    expect(escapeCsvCell('plain')).toBe('"plain"');
    expect(escapeCsvCell('a "quoted" word')).toBe('"a ""quoted"" word"');
    expect(escapeCsvCell('left,right')).toBe('"left,right"');
    expect(escapeCsvCell(42)).toBe('"42"');
    expect(escapeCsvCell(null)).toBe('""');
    expect(escapeCsvCell(undefined)).toBe('""');
  });

  test('keeps values containing commas and newlines inside one column', () => {
    const csv = buildCsv(['A', 'B'], [['x,y', 'line1\nline2']]);
    expect(csv).toBe('"A","B"\r\n"x,y","line1\nline2"');
  });

  test('uses CRLF between rows and keeps empty data sets valid', () => {
    expect(buildCsv(['A'], [['1'], ['2']])).toBe('"A"\r\n"1"\r\n"2"');
    expect(buildCsv(['A', 'B'], [])).toBe('"A","B"');
  });
});

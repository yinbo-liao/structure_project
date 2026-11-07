import { canonicalNdtMethod, findDuplicateRequestGroups, ndtRequestKey } from './ndtRequests';

const base = {
  project_id: 1,
  system_no: 'DWG-1',
  line_no: 'type-I',
  spool_no: '1',
  joint_no: 'J-1',
  ndt_type: 'PT',
};

describe('ndtRequests helpers', () => {
  test('canonicalises method casing and whitespace', () => {
    expect(canonicalNdtMethod(' ut ')).toBe('UT');
    expect(canonicalNdtMethod('')).toBe('');
    expect(canonicalNdtMethod(null)).toBe('');
  });

  test('builds the same key regardless of field casing on the method', () => {
    expect(ndtRequestKey(1, { ...base, ndt_type: 'pt' })).toBe(ndtRequestKey(1, base));
    expect(ndtRequestKey(1, base)).not.toBe(ndtRequestKey(2, base));
  });

  test('keeps one group per project/joint/method and ignores single rows', () => {
    const rows = [
      { id: 1, ...base },
      { id: 2, ...base },
      { id: 3, ...base, joint_no: 'J-2' },
    ];

    const groups = findDuplicateRequestGroups(rows, 1);

    expect(groups).toHaveLength(1);
    expect(groups[0].ids).toEqual([1, 2]);
  });

  test('keeps the most complete record of a duplicate group', () => {
    const rows = [
      { id: 1, ...base },
      { id: 2, ...base, request_time: '2026-01-01T00:00:00', ndt_report_no: 'PT-REPORT-0001' },
      { id: 3, ...base, created_at: '2026-01-01T00:00:00' },
    ];

    expect(findDuplicateRequestGroups(rows, 1)[0].keepId).toBe(2);
  });
});

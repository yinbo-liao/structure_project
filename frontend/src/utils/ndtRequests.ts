/**
 * Helpers for the NDT request screen.
 *
 * The screen groups requests by project + system/line/spool/joint + method.
 * The same key was built inline in four places (existing set, existing map,
 * duplicate scan, CSV export), which is exactly the kind of duplication that
 * drifts. Keep it here and unit-test it.
 */

/** Trim + upper-case an NDT method so "rt" and " RT " compare equal. */
export function canonicalNdtMethod(method: string | null | undefined): string {
  return (method ?? '').trim().toUpperCase();
}

export interface NdtRequestKeyFields {
  system_no?: string | null;
  line_no?: string | null;
  spool_no?: string | null;
  joint_no?: string | null;
  ndt_type?: string | null;
}

/** Stable identity of one required NDT request: project + joint + method. */
export function ndtRequestKey(projectId: number | undefined, row: NdtRequestKeyFields): string {
  return [
    projectId || 0,
    row.system_no || '',
    row.line_no || '',
    row.spool_no || '',
    row.joint_no || '',
    canonicalNdtMethod(row.ndt_type),
  ].join('-');
}

export interface DuplicateRequestGroup {
  key: string;
  ids: number[];
  keepId: number;
}

/**
 * Group requests that share a key. A group is only reported when it holds more
 * than one record; the record with the most filled-in fields is marked `keepId`.
 */
export function findDuplicateRequestGroups<T extends NdtRequestKeyFields & {
  id: number;
  request_time?: string | null;
  ndt_report_no?: string | null;
  ndt_result?: string | null;
  created_at?: string | null;
}>(rows: T[], projectId: number | undefined): DuplicateRequestGroup[] {
  const groups = new Map<string, T[]>();
  rows.forEach((row) => {
    const key = ndtRequestKey(projectId, row);
    const list = groups.get(key) || [];
    list.push(row);
    groups.set(key, list);
  });

  const score = (row: T) =>
    (row.request_time ? 2 : 0) +
    (row.ndt_report_no ? 2 : 0) +
    (row.ndt_result ? 1 : 0) +
    (row.created_at ? 1 : 0);

  const out: DuplicateRequestGroup[] = [];
  groups.forEach((list, key) => {
    if (list.length < 2) return;
    let best = list[0];
    list.forEach((item) => {
      if (score(item) > score(best)) best = item;
    });
    out.push({ key, ids: list.map((x) => x.id), keepId: best.id });
  });
  return out;
}

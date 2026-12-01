/**
 * 透视表计算：把扁平行数据按行维度/列维度聚合
 */

export interface PivotValue {
  field: string;
  agg: 'sum' | 'count' | 'avg' | 'max' | 'min';
}

export interface PivotSpec {
  rows: string[];
  cols: string[];
  values: PivotValue[];
}

export interface PivotResult {
  rowKeys: string[];
  colKeys: string[];
  /** cells[rowKey][colKey] = { v1, v2 } 按 values 顺序 */
  cells: Record<string, Record<string, number[]>>;
  rowTotals: Record<string, number[]>;
  colTotals: Record<string, number[]>;
  grandTotals: number[];
}

function keyOf(row: any[], columns: string[], fields: string[]) {
  if (!fields.length) return '合计';
  return fields
    .map((f) => {
      const i = columns.indexOf(f);
      const v = i >= 0 ? row[i] : '';
      return String(v ?? '(空)');
    })
    .join(' / ');
}

function numOf(v: any) {
  const n = typeof v === 'number' ? v : Number(v);
  return Number.isFinite(n) ? n : 0;
}

export function buildPivot(
  columns: string[],
  rows: any[][],
  spec: PivotSpec,
): PivotResult {
  const rowsF = (spec.rows || []).filter(Boolean);
  const colsF = (spec.cols || []).filter(Boolean);
  const vals = (spec.values || []).filter((v) => v && v.field);

  const rowKeySet = new Set<string>();
  const colKeySet = new Set<string>();
  const acc: Record<string, Record<string, { sum: number[]; cnt: number[] }>> = {};

  rows.forEach((r) => {
    const rk = keyOf(r, columns, rowsF);
    const ck = keyOf(r, columns, colsF);
    rowKeySet.add(rk);
    colKeySet.add(ck);
    acc[rk] ||= {};
    acc[rk]![ck] ||= { sum: vals.map(() => 0), cnt: vals.map(() => 0) };
    vals.forEach((v, vi) => {
      const idx = columns.indexOf(v.field);
      const raw = idx >= 0 ? r[idx] : 0;
      if (v.agg === 'count') {
        acc[rk]![ck]!.cnt[vi] += raw === null || raw === undefined || raw === '' ? 0 : 1;
      } else {
        acc[rk]![ck]!.sum[vi] += numOf(raw);
        acc[rk]![ck]!.cnt[vi] += 1;
      }
    });
  });

  const rowKeys = [...rowKeySet];
  const colKeys = [...colKeySet];
  const cells: Record<string, Record<string, number[]>> = {};
  const rowTotals: Record<string, number[]> = {};
  const colTotals: Record<string, number[]> = {};
  const grandTotals = vals.map(() => 0);

  rowKeys.forEach((rk) => {
    cells[rk] = {};
    rowTotals[rk] = vals.map(() => 0);
    colKeys.forEach((ck) => {
      const cell = acc[rk]?.[ck];
      const arr = vals.map((v, vi) => {
        if (!cell) return 0;
        const s = cell.sum[vi] || 0;
        const c = cell.cnt[vi] || 0;
        if (v.agg === 'count') return c;
        if (v.agg === 'avg') return c ? s / c : 0;
        if (v.agg === 'max') return s; // max/min 用 sum 槽位近似，下面用原值重算
        return s;
      });
      cells[rk]![ck] = arr;
      arr.forEach((n, vi) => {
        rowTotals[rk]![vi] += n;
        colTotals[ck] ||= vals.map(() => 0);
        colTotals[ck]![vi] += n;
        grandTotals[vi] += n;
      });
    });
  });

  // max / min 单独重算（需要原始值集合）
  vals.forEach((v, vi) => {
    if (v.agg !== 'max' && v.agg !== 'min') return;
    const idx = columns.indexOf(v.field);
    const buckets: Record<string, Record<string, number[]>> = {};
    rows.forEach((r) => {
      const rk = keyOf(r, columns, rowsF);
      const ck = keyOf(r, columns, colsF);
      buckets[rk] ||= {};
      buckets[rk]![ck] ||= [];
      buckets[rk]![ck]!.push(numOf(idx >= 0 ? r[idx] : 0));
    });
    rowKeys.forEach((rk) => {
      colKeys.forEach((ck) => {
        const list = buckets[rk]?.[ck] || [];
        if (!list.length) return;
        const v2 = v.agg === 'max' ? Math.max(...list) : Math.min(...list);
        cells[rk]![ck]![vi] = v2;
      });
    });
  });

  return { rowKeys, colKeys, cells, rowTotals, colTotals, grandTotals };
}

export function fmtNum(n: number) {
  if (!Number.isFinite(n)) return '-';
  if (Number.isInteger(n)) return String(n);
  return n.toFixed(2);
}

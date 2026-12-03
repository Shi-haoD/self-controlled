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

  // max / min 需要原始值集合：先按单元格收集，再取极值
  const rawCells: Record<string, Record<string, number[][]>> = {};
  if (vals.some((v) => v.agg === 'max' || v.agg === 'min')) {
    rows.forEach((r) => {
      const rk = keyOf(r, columns, rowsF);
      const ck = keyOf(r, columns, colsF);
      rawCells[rk] ||= {};
      rawCells[rk]![ck] ||= vals.map(() => []);
      vals.forEach((v, vi) => {
        const idx = columns.indexOf(v.field);
        rawCells[rk]![ck]![vi]!.push(numOf(idx >= 0 ? r[idx] : 0));
      });
    });
  }

  rowKeys.forEach((rk) => {
    cells[rk] = {};
    colKeys.forEach((ck) => {
      const cell = acc[rk]?.[ck];
      cells[rk]![ck] = vals.map((v, vi) => {
        if (!cell) return 0;
        const s = cell.sum[vi] || 0;
        const c = cell.cnt[vi] || 0;
        if (v.agg === 'count') return c;
        if (v.agg === 'avg') return c ? s / c : 0;
        if (v.agg === 'max' || v.agg === 'min') {
          const list = rawCells[rk]?.[ck]?.[vi] || [];
          if (!list.length) return 0;
          return v.agg === 'max' ? Math.max(...list) : Math.min(...list);
        }
        return s;
      });
    });
  });

  /**
   * 合计行/列按聚合方式折叠子项（口径与单元格一致）：
   * - sum / count：求和（count 的合计即总条数）
   * - avg：用 sum/cnt 加权平均（以各单元格的行数为权重，等价于对原始行整体求平均）
   * - max / min：取所有非空子项的最大值 / 最小值
   */
  const foldTotal = (vi: number, parts: { v: number; sum: number; cnt: number }[]) => {
    const agg = vals[vi]!.agg;
    if (agg === 'avg') {
      const sum = parts.reduce((a, p) => a + p.sum, 0);
      const cnt = parts.reduce((a, p) => a + p.cnt, 0);
      return cnt ? sum / cnt : 0;
    }
    if (!parts.length) return 0;
    const nums = parts.map((p) => p.v);
    if (agg === 'max') return Math.max(...nums);
    if (agg === 'min') return Math.min(...nums);
    return nums.reduce((a, b) => a + b, 0);
  };

  rowKeys.forEach((rk) => {
    rowTotals[rk] = vals.map((_, vi) => {
      const parts = colKeys
        .filter((ck) => acc[rk]?.[ck])
        .map((ck) => ({
          v: cells[rk]![ck]![vi] || 0,
          sum: acc[rk]![ck]!.sum[vi] || 0,
          cnt: acc[rk]![ck]!.cnt[vi] || 0,
        }));
      return foldTotal(vi, parts);
    });
  });

  colKeys.forEach((ck) => {
    colTotals[ck] = vals.map((_, vi) => {
      const parts = rowKeys
        .filter((rk) => acc[rk]?.[ck])
        .map((rk) => ({
          v: cells[rk]![ck]![vi] || 0,
          sum: acc[rk]![ck]!.sum[vi] || 0,
          cnt: acc[rk]![ck]!.cnt[vi] || 0,
        }));
      return foldTotal(vi, parts);
    });
  });

  vals.forEach((_, vi) => {
    const parts: { v: number; sum: number; cnt: number }[] = [];
    rowKeys.forEach((rk) => {
      colKeys.forEach((ck) => {
        const cell = acc[rk]?.[ck];
        if (!cell) return;
        parts.push({ v: cells[rk]![ck]![vi] || 0, sum: cell.sum[vi] || 0, cnt: cell.cnt[vi] || 0 });
      });
    });
    grandTotals[vi] = foldTotal(vi, parts);
  });

  return { rowKeys, colKeys, cells, rowTotals, colTotals, grandTotals };
}

export function fmtNum(n: number) {
  if (!Number.isFinite(n)) return '-';
  if (Number.isInteger(n)) return String(n);
  return n.toFixed(2);
}

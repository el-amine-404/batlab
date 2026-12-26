import { ChartArea, ChartBar, ChartColumn, ChartLine, ChartPie, LayoutGrid, SlidersHorizontal, Table, type LucideIcon } from "lucide-react";

export type View = "bars" | "columns" | "donut" | "line" | "area" | "tiles" | "table";

const SHOWN: Record<View, { label: string; Icon: typeof ChartBar }> = {
  bars: { label: "Bars", Icon: ChartBar },
  columns: { label: "Columns", Icon: ChartColumn },
  donut: { label: "Donut", Icon: ChartPie },
  line: { label: "Line", Icon: ChartLine },
  area: { label: "Area", Icon: ChartArea },
  tiles: { label: "Tiles", Icon: LayoutGrid },
  table: { label: "Table", Icon: Table },
};

/** Which kind of chart a card draws its numbers as. */
export function ViewPicker<T extends View>({ views, value, onChange }: { views: readonly T[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="ctl"><span className="cap" aria-hidden><ChartPie size={13} />Chart</span>
    <div className="picker" role="group" aria-label="Chart type">
      {views.map((v) => {
        const { label, Icon } = SHOWN[v];
        return (
          <button key={v} aria-pressed={value === v} onClick={() => onChange(v)} aria-label={label} title={label}>
            <Icon size={18} aria-hidden />
          </button>
        );
      })}
    </div></div>
  );
}

/** A choice that changes what the card counts: a caption with an icon says it is a filter. */
export function Seg<T extends string>({ options, value, onChange, label, Icon = SlidersHorizontal }: {
  options: readonly (readonly [T, string])[]; value: T; onChange: (v: T) => void; label: string; Icon?: LucideIcon;
}) {
  return (
    <div className="ctl"><span className="cap" aria-hidden><Icon size={13} />{label}</span>
      <div className="seg" role="group" aria-label={label}>
        {options.map(([v, text]) => <button key={v} aria-pressed={value === v} onClick={() => onChange(v)}>{text}</button>)}
      </div>
    </div>
  );
}

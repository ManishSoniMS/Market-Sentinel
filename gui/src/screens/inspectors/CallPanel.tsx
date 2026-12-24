import { day } from "../../lib/format";
import { useCall } from "../../lib/queries";
import { Load, Sources } from "../../shell/Screen";
import { GroupedList } from "../../ui/GroupedList";

const show = (v: unknown) => (v == null || v === "" ? null : typeof v === "string" && /^\d{4}-\d{2}-\d{2}$/.test(v) ? day(v) : String(v));
const rows = (o: Record<string, unknown>) =>
  Object.entries(o).map(([k, v]): [string, string | null] => [k.replaceAll("_", " "), show(v)]);

export function CallPanel({ id }: { id: string }) {
  return (
    <Load query={useCall(id)} what="The call">
      {(d, envelope) => (
        <>
          <GroupedList title={`Call ${d.call.id}`} rows={rows(d.call)} />
          {d.adjustments.map((a, i) => <GroupedList key={i} title="Adjustment (original values kept)" rows={rows(a)} />)}
          {d.chart_shadow && <GroupedList title="Shadow check" rows={rows(d.chart_shadow)} />}
          <Sources envelopes={[envelope]} />
        </>
      )}
    </Load>
  );
}

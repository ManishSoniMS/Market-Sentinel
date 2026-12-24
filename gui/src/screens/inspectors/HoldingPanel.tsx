import { cash, day, number, pct, price } from "../../lib/format";
import { usePortfolio } from "../../lib/queries";
import { useApp, useSelection } from "../../shell/context";
import { Load, Sources } from "../../shell/Screen";
import { Button } from "../../ui/Button";
import { EmptyState } from "../../ui/EmptyState";
import { GroupedList } from "../../ui/GroupedList";

export function HoldingPanel({ ticker }: { ticker: string }) {
  const app = useApp();
  const { select } = useSelection();
  return (
    <Load query={usePortfolio()} what="The holding">
      {(d, envelope) => {
        const p = d.positions.find((x) => x.ticker === ticker);
        if (!p) return <EmptyState title={`${ticker} is not held.`} />;
        return (
          <>
            <GroupedList title={p.ticker} rows={[
              ["Purpose", p.purpose], ["Quantity", number(p.qty, 4)], ["Average cost", price(p.avg_cost, p.currency)],
              ["Invested", cash(p.invested, p.currency)], ["Last price", price(p.last_price, p.currency)],
              ["Price date", day(p.price_as_of)], ["Value", cash(p.market_value, p.currency)],
              ["Unrealised", cash(p.unrealized_amt, p.currency, undefined, true)], ["Unrealised %", pct(p.unrealized_pct)],
              ["Days to long term", number(p.days_to_ltcg, 0)],
            ]} />
            <GroupedList title="FIFO lots, oldest first" rows={(p.lot_rows ?? []).map((l, i) => [`${i + 1}. ${day(l.date)}`, `${number(l.qty, 4)} at ${price(l.price, p.currency)}`])} />
            <div className="flex gap-2">
              <Button disabledReason={app.writeBlock} onClick={() => app.openForm("sell", { ticker: p.ticker, qty: String(p.qty), price: String(p.last_price ?? "") })}>Sell</Button>
              <Button onClick={() => select("idea", p.ticker)}>Chart and news</Button>
            </div>
            <Sources envelopes={[envelope]} />
          </>
        );
      }}
    </Load>
  );
}

import { Route, Routes } from "react-router";
import { Calls } from "./screens/Calls";
import { Ideas } from "./screens/Ideas";
import { Ledger } from "./screens/Ledger";
import { More, Placeholder } from "./screens/Placeholder";
import { Portfolio } from "./screens/Portfolio";
import { Reports } from "./screens/Reports";
import { Today } from "./screens/Today";
import { ALL } from "./shell/nav";

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<Today />} />
      <Route path="/reports/:kind?" element={<Reports />} />
      <Route path="/ideas" element={<Ideas />} />
      <Route path="/calls" element={<Calls />} />
      <Route path="/portfolio" element={<Portfolio />} />
      <Route path="/ledger" element={<Ledger />} />
      <Route path="/more" element={<More />} />
      {ALL.filter((i) => !i.ready).map((i) => <Route key={i.path} path={i.path} element={<Placeholder />} />)}
      <Route path="*" element={<Placeholder />} />
    </Routes>
  );
}
